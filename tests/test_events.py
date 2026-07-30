"""Tests for Telethon event → chatmux Event conversion and handler dispatch."""

from datetime import datetime, timezone

from events import message_to_event, register_event_handlers


class FakeSender:
    first_name = "Matt"
    last_name = None


# ⚠️ 這個 FakeMsg 與 tests/test_media.py 裡的同名類別**無關**——那個只需要媒體屬性，
# 這個還要 id/chat_id/sender_id/date/get_sender。各自留在自己的檔案，不要合併或互相 import。
class FakeMsg:
    def __init__(self, **kw):
        self.photo = kw.get("photo")
        self.video = kw.get("video")
        self.sticker = kw.get("sticker")
        self.document = kw.get("document")
        self.file = kw.get("file")
        self.text = kw.get("text")
        self.id = kw.get("id", 1)
        self.chat_id = kw.get("chat_id", -100)
        self.sender_id = kw.get("sender_id", 7869659098)
        self.date = kw.get("date", datetime(2026, 7, 31, tzinfo=timezone.utc))

    async def get_sender(self):
        return FakeSender()


async def test_photo_with_caption_carries_text():
    evt = await message_to_event(FakeMsg(photo=object(), text="a cat"))
    assert evt["content"]["type"] == "image"
    assert evt["content"]["text"] == "a cat"


async def test_photo_without_caption_omits_text():
    evt = await message_to_event(FakeMsg(photo=object(), text=""))
    assert evt["content"]["type"] == "image"
    assert "text" not in evt["content"]


async def test_video_with_caption_carries_text():
    evt = await message_to_event(FakeMsg(video=object(), text="clip"))
    assert evt["content"]["type"] == "video"
    assert evt["content"]["text"] == "clip"


async def test_plain_text_unchanged():
    evt = await message_to_event(FakeMsg(text="hello"))
    assert evt["content"] == {"type": "text", "text": "hello"}


class FakeStickerId:
    id = 555


async def test_sticker_with_caption_carries_text():
    msg = FakeMsg(sticker=FakeStickerId(), document=object(), text="lol")
    evt = await message_to_event(msg)
    assert evt["content"]["type"] == "sticker"
    assert evt["content"]["text"] == "lol"


async def test_document_with_caption_carries_text():
    msg = FakeMsg(document=object(), text="the report")
    evt = await message_to_event(msg)
    assert evt["content"]["type"] == "file"
    assert evt["content"]["text"] == "the report"


async def test_photo_with_none_caption_omits_text():
    # Telethon leaves .text as None (not "") on a media message with no caption.
    # An unguarded assignment would turn 2180 image rows' content_text from NULL
    # into JSON null/"" and quietly change every existing query's shape.
    evt = await message_to_event(FakeMsg(photo=object(), text=None))
    assert "text" not in evt["content"]


# --- edit dispatch ----------------------------------------------------------


class SpyResponder:
    def __init__(self):
        self.notifications = []

    def notify(self, method, params):
        self.notifications.append((method, params))


class SpyClient:
    """只捕捉 @client.on 註冊的 handler，不連網路。"""

    def __init__(self):
        self.handlers = []

    def on(self, event_builder):
        def deco(fn):
            self.handlers.append((type(event_builder).__name__, fn))
            return fn

        return deco


def _handler(client, name_fragment):
    for _, fn in client.handlers:
        if name_fragment in fn.__name__:
            return fn
    raise AssertionError(f"handler {name_fragment} not registered")


def _edit_event(msg):
    class Ev:
        message = msg

        async def get_chat(self):
            return object()  # 非 User、非 Channel ⇒ group

    return Ev()


def _events(responder):
    return [p for m, p in responder.notifications if m == "event"]


async def test_media_edit_is_forwarded_with_empty_text():
    client, responder = SpyClient(), SpyResponder()
    register_event_handlers(client, responder)

    msg = FakeMsg(photo=object(), text="", id=21944, chat_id=-1004473403544)
    msg.edit_date = msg.date

    # 直接驅動 dispatch，而不是測純函式：
    # 「測到函式不等於測到呼叫」——F11 踩過（見 chat.nvim 母筆記）
    await _handler(client, "edited")(_edit_event(msg))

    evts = _events(responder)
    assert evts and evts[-1]["type"] == "edit"
    # core requires content.text to be a string on an edit (ingest.ts), so a
    # caption-less media edit has to say "" rather than say nothing.
    assert evts[-1]["content"]["text"] == ""


async def test_media_edit_with_caption_carries_caption():
    client, responder = SpyClient(), SpyResponder()
    register_event_handlers(client, responder)
    msg = FakeMsg(photo=object(), text="new caption", id=21945, chat_id=-1004473403544)
    msg.edit_date = msg.date

    await _handler(client, "edited")(_edit_event(msg))
    evt = _events(responder)[-1]
    assert evt["type"] == "edit"
    assert evt["content"]["text"] == "new caption"


async def test_media_edit_keeps_its_content_type():
    # The edit must stay an image edit. If it were flattened to text, core would
    # overwrite the row's content_type and the photo would stop rendering — the
    # "[圖片載入中…] forever" shape (F9's R15) rather than a caption change.
    client, responder = SpyClient(), SpyResponder()
    register_event_handlers(client, responder)
    msg = FakeMsg(photo=object(), text="cap", id=21946, chat_id=-1004473403544)
    msg.edit_date = msg.date

    await _handler(client, "edited")(_edit_event(msg))
    assert _events(responder)[-1]["content"]["type"] == "image"


async def test_edit_without_chat_id_is_still_skipped():
    # Unrelated early return that must survive: message_to_event does
    # str(msg.chat_id) unguarded, so a None here fabricates a chat named "None".
    client, responder = SpyClient(), SpyResponder()
    register_event_handlers(client, responder)
    msg = FakeMsg(photo=object(), text="x", id=21947, chat_id=None)
    msg.edit_date = msg.date

    await _handler(client, "edited")(_edit_event(msg))
    assert _events(responder) == []
