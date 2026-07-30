"""Tests for media routing and the get_media RPC handler."""

import base64

import pytest

from media import media_route, handle_get_media


class FakeFile:
    def __init__(self, mime_type=None, name=None):
        self.mime_type = mime_type
        self.name = name


class FakeMsg:
    def __init__(self, photo=None, video=None, sticker=None, document=None, file=None):
        self.photo = photo
        self.video = video
        self.sticker = sticker
        self.document = document
        self.file = file


def test_photo_downloads():
    msg = FakeMsg(photo=object(), file=FakeFile("image/jpeg", None))
    assert media_route(msg) == "download"


# ⚠️ 真實 Telethon 的 msg.sticker 是 msg.document 的「過濾視圖」
# （telethon/tl/custom/message.py：sticker = _document_by_attribute(DocumentAttributeSticker)），
# 所以一則貼圖訊息的 sticker 與 document **同時為真**。以下貼圖案例一律兩個都設，
# 否則實作把 document 判斷寫在 sticker 之前也會全綠——而那正是 R3 最怕的破口。
def test_static_sticker_downloads():
    msg = FakeMsg(sticker=object(), document=object(), file=FakeFile("image/webp", "sticker.webp"))
    assert media_route(msg) == "download"


def test_animated_sticker_unsupported_even_though_document_is_truthy():
    # 順序鎖定測試：document 分支若排在 sticker 之前，這則 .tgs 會被誤判成可下載，
    # 拿到 Lottie JSON 餵給 image.nvim ⇒ 破圖。這比缺圖更糟（R3）。
    msg = FakeMsg(
        sticker=object(),
        document=object(),
        file=FakeFile("application/x-tgsticker", "AnimatedSticker.tgs"),
    )
    assert media_route(msg) == "unsupported_type"


def test_video_sticker_unsupported():
    msg = FakeMsg(sticker=object(), document=object(), file=FakeFile("video/webm", "sticker.webm"))
    assert media_route(msg) == "unsupported_type"


def test_sticker_with_unknown_mime_is_conservative():
    # 未知 mime 一律保守：破圖比缺圖糟（R3）
    msg = FakeMsg(sticker=object(), document=object(), file=FakeFile(None, None))
    assert media_route(msg) == "unsupported_type"


def test_video_downloads():
    msg = FakeMsg(video=object(), file=FakeFile("video/mp4", "clip.mp4"))
    assert media_route(msg) == "download"


def test_document_downloads():
    msg = FakeMsg(document=object(), file=FakeFile("application/pdf", "a.pdf"))
    assert media_route(msg) == "download"


def test_no_media_unsupported():
    assert media_route(FakeMsg()) == "unsupported_type"


def test_none_message_is_gone():
    assert media_route(None) == "gone"


# --- handle_get_media -------------------------------------------------------


class FakeClient:
    def __init__(self, msg=None, data=b""):
        self._msg = msg
        self._data = data
        self.download_calls = 0

    async def get_messages(self, entity, ids=None):
        return self._msg

    async def download_media(self, msg, file=None):
        self.download_calls += 1
        return self._data


PARAMS = {"platform_message_id": "21944", "chat_id": "-1004473403544", "raw": None}


async def test_returns_bytes_and_mime():
    msg = FakeMsg(photo=object(), file=FakeFile("image/jpeg", "photo.jpg"))
    client = FakeClient(msg, b"\xff\xd8\xff-jpeg-bytes")
    out = await handle_get_media(client, PARAMS)
    assert base64.b64decode(out["bytes_base64"]) == b"\xff\xd8\xff-jpeg-bytes"
    assert out["mime"] == "image/jpeg"
    assert out["file_name"] == "photo.jpg"


async def test_missing_message_is_gone_without_downloading():
    client = FakeClient(None)
    out = await handle_get_media(client, PARAMS)
    assert out == {"unavailable": "gone"}
    assert client.download_calls == 0


async def test_zero_bytes_is_gone():
    msg = FakeMsg(photo=object(), file=FakeFile("image/jpeg", None))
    client = FakeClient(msg, b"")
    assert await handle_get_media(client, PARAMS) == {"unavailable": "gone"}


async def test_none_bytes_is_gone():
    # download_media is typed `str | bytes | None` and returns None when the
    # message carries nothing downloadable. `if not data` must cover it —
    # `len(data) == 0` would raise TypeError and surface as a fake "gone".
    msg = FakeMsg(photo=object(), file=FakeFile("image/jpeg", None))
    client = FakeClient(msg, None)
    assert await handle_get_media(client, PARAMS) == {"unavailable": "gone"}


async def test_animated_sticker_not_downloaded():
    msg = FakeMsg(sticker=object(), document=object(), file=FakeFile("application/x-tgsticker", "a.tgs"))
    client = FakeClient(msg, b"lottie")
    out = await handle_get_media(client, PARAMS)
    assert out == {"unavailable": "unsupported_type"}
    assert client.download_calls == 0


async def test_file_name_omitted_when_absent():
    msg = FakeMsg(photo=object(), file=FakeFile("image/jpeg", None))
    out = await handle_get_media(FakeClient(msg, b"x"), PARAMS)
    assert "file_name" not in out


async def test_missing_mime_falls_back_to_octet_stream():
    msg = FakeMsg(photo=object(), file=None)
    out = await handle_get_media(FakeClient(msg, b"x"), PARAMS)
    assert out["mime"] == "application/octet-stream"


async def test_unexpected_error_propagates_for_retry():
    # `unavailable` means "asking again won't help" and core caches it forever.
    # A transient failure is not that: swallowing it into "gone" would hide a
    # photo that is still there, with no way back short of editing
    # negative.json by hand. Letting it raise means core writes a 24h TTL
    # negative cache and tries again tomorrow.
    class Boom(FakeClient):
        async def get_messages(self, entity, ids=None):
            raise RuntimeError("network down")

    with pytest.raises(RuntimeError, match="network down"):
        await handle_get_media(Boom(), PARAMS)


async def test_ids_passed_as_int_not_string():
    # chat_id/platform_message_id arrive as strings from core; Telethon needs ints.
    # Passing "21944" through makes get_messages return None => a silent fake "gone".
    seen = {}

    class Recording(FakeClient):
        async def get_messages(self, entity, ids=None):
            seen["entity"] = entity
            seen["ids"] = ids
            return self._msg

    msg = FakeMsg(photo=object(), file=FakeFile("image/jpeg", None))
    await handle_get_media(Recording(msg, b"x"), PARAMS)
    assert seen["entity"] == -1004473403544
    assert seen["ids"] == 21944
