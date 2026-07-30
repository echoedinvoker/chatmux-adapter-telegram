"""Tests for Telethon event → chatmux Event conversion and handler dispatch."""

from datetime import datetime, timezone

from telethon.tl.types import User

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


class SpyIndex:
    def __init__(self):
        self.puts = []

    def put(self, message_id, chat_id):
        self.puts.append((message_id, chat_id))

    def put_many(self, rows):
        self.puts.extend(rows)

    def get(self, message_id):
        for mid, cid in self.puts:
            if mid == message_id:
                return cid
        return None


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
    register_event_handlers(client, responder, SpyIndex())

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
    register_event_handlers(client, responder, SpyIndex())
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
    register_event_handlers(client, responder, SpyIndex())
    msg = FakeMsg(photo=object(), text="cap", id=21946, chat_id=-1004473403544)
    msg.edit_date = msg.date

    await _handler(client, "edited")(_edit_event(msg))
    assert _events(responder)[-1]["content"]["type"] == "image"


async def test_edit_without_chat_id_is_still_skipped():
    # Unrelated early return that must survive: message_to_event does
    # str(msg.chat_id) unguarded, so a None here fabricates a chat named "None".
    client, responder = SpyClient(), SpyResponder()
    register_event_handlers(client, responder, SpyIndex())
    msg = FakeMsg(photo=object(), text="x", id=21947, chat_id=None)
    msg.edit_date = msg.date

    await _handler(client, "edited")(_edit_event(msg))
    assert _events(responder) == []


# --- DM index writes --------------------------------------------------------


def _new_message_event(msg, chat):
    class Ev:
        message = msg

        async def get_chat(self):
            return chat

    return Ev()


async def test_direct_message_is_indexed():
    client, responder, idx = SpyClient(), SpyResponder(), SpyIndex()
    register_event_handlers(client, responder, idx)
    msg = FakeMsg(text="hi", id=21691, chat_id=7869659098)

    await _handler(client, "new_message")(_new_message_event(msg, User(id=7869659098)))
    assert (21691, 7869659098) in idx.puts


async def test_group_message_is_not_indexed():
    # Group deletions already carry a peer, so indexing them would grow the
    # table for nothing.
    client, responder, idx = SpyClient(), SpyResponder(), SpyIndex()
    register_event_handlers(client, responder, idx)
    msg = FakeMsg(text="hi", id=5241, chat_id=-1004473403544)

    await _handler(client, "new_message")(_new_message_event(msg, object()))
    assert idx.puts == []


async def test_direct_message_is_still_forwarded():
    # Indexing is a side effect; it must not swallow the event itself.
    client, responder, idx = SpyClient(), SpyResponder(), SpyIndex()
    register_event_handlers(client, responder, idx)
    msg = FakeMsg(text="hi", id=21691, chat_id=7869659098)

    await _handler(client, "new_message")(_new_message_event(msg, User(id=7869659098)))
    evts = _events(responder)
    assert len(evts) == 1
    assert evts[0]["chat"]["type"] == "direct"


# --- DM deletion ------------------------------------------------------------


async def test_dm_delete_uses_index():
    client, responder, idx = SpyClient(), SpyResponder(), SpyIndex()
    register_event_handlers(client, responder, idx)
    idx.put(21691, 7869659098)

    class Ev:
        deleted_ids = [21691]
        chat_id = None

    await _handler(client, "deleted")(Ev())
    evts = _events(responder)
    assert len(evts) == 1
    assert evts[0]["type"] == "unsend"
    assert evts[0]["chat"]["platform_id"] == "7869659098"
    assert evts[0]["platform_message_id"] == "21691"


async def test_dm_delete_miss_emits_nothing():
    # A miss stays a miss. Guessing a chat would retract someone else's message.
    client, responder, idx = SpyClient(), SpyResponder(), SpyIndex()
    register_event_handlers(client, responder, idx)

    class Ev:
        deleted_ids = [999999]
        chat_id = None

    await _handler(client, "deleted")(Ev())
    assert _events(responder) == []


async def test_group_delete_still_uses_event_chat_id():
    client, responder, idx = SpyClient(), SpyResponder(), SpyIndex()
    register_event_handlers(client, responder, idx)

    class Ev:
        deleted_ids = [5241]
        chat_id = -1004473403544

    await _handler(client, "deleted")(Ev())
    evts = _events(responder)
    assert evts[0]["chat"]["platform_id"] == "-1004473403544"


async def test_group_delete_does_not_consult_the_index():
    # The event's own peer wins. Falling back to a stale index entry for an id
    # that also exists in some DM would retract the wrong message.
    client, responder, idx = SpyClient(), SpyResponder(), SpyIndex()
    register_event_handlers(client, responder, idx)
    idx.put(5241, 7869659098)

    class Ev:
        deleted_ids = [5241]
        chat_id = -1004473403544

    await _handler(client, "deleted")(Ev())
    assert _events(responder)[0]["chat"]["platform_id"] == "-1004473403544"


async def test_multiple_deleted_ids_emit_one_event_each():
    # 協定明文：一次刪多則要逐則送（docs/adapter-protocol.md §unsend）
    client, responder, idx = SpyClient(), SpyResponder(), SpyIndex()
    register_event_handlers(client, responder, idx)
    idx.put(1, 100)
    idx.put(2, 100)

    class Ev:
        deleted_ids = [1, 2]
        chat_id = None

    await _handler(client, "deleted")(Ev())
    assert len(_events(responder)) == 2


async def test_partial_index_hit_emits_only_the_hit():
    client, responder, idx = SpyClient(), SpyResponder(), SpyIndex()
    register_event_handlers(client, responder, idx)
    idx.put(1, 100)

    class Ev:
        deleted_ids = [1, 999999]
        chat_id = None

    await _handler(client, "deleted")(Ev())
    evts = _events(responder)
    assert len(evts) == 1
    assert evts[0]["platform_message_id"] == "1"
