import asyncio
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from handlers import handle_get_contacts, handle_get_chats, handle_backfill, handle_send_message


def make_user(id, first_name, last_name=None):
    user = MagicMock()
    user.id = id
    user.first_name = first_name
    user.last_name = last_name or ""
    return user


def make_dialog(id, name, entity_type="user", megagroup=False):
    dialog = MagicMock()
    dialog.id = id
    dialog.name = name

    entity = MagicMock()
    entity.id = id
    entity.megagroup = megagroup

    if entity_type == "user":
        entity.__class__.__name__ = "User"
        from telethon.tl.types import User
        entity.__class__ = User
    elif entity_type == "chat":
        entity.__class__.__name__ = "Chat"
        from telethon.tl.types import Chat
        entity.__class__ = Chat
    elif entity_type == "channel":
        entity.__class__.__name__ = "Channel"
        from telethon.tl.types import Channel
        entity.__class__ = Channel

    dialog.entity = entity
    dialog.date = MagicMock()
    dialog.date.timestamp = MagicMock(return_value=1700000000)
    return dialog


def make_message(id, chat_id=100, text="hi"):
    msg = MagicMock()
    msg.id = id
    msg.text = text
    msg.date.timestamp.return_value = 1700000000
    msg.sender_id = 111
    msg.chat_id = chat_id
    msg.photo = None
    msg.video = None
    msg.sticker = None
    msg.document = None
    msg.action = None
    sender = MagicMock()
    sender.first_name = "Alice"
    sender.last_name = ""
    msg.get_sender = AsyncMock(return_value=sender)
    return msg


def make_backfill_client(messages, entity_type="user"):
    from telethon.tl.types import User, Chat

    client = MagicMock()
    chat_entity = MagicMock()
    chat_entity.__class__ = User if entity_type == "user" else Chat
    client.get_messages = AsyncMock(return_value=messages)
    client.get_entity = AsyncMock(return_value=chat_entity)
    return client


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


def make_contacts_client(users):
    # TelegramClient has no get_contacts method — the raw request is invoked by
    # calling the client itself, so the fake has to be callable and awaitable.
    contacts_result = MagicMock()
    contacts_result.users = users
    return AsyncMock(return_value=contacts_result)


class TestGetContacts:
    async def test_returns_contacts_in_protocol_format(self):
        client = make_contacts_client([
            make_user(111, "Alice", "Wang"),
            make_user(222, "Bob"),
        ])

        result = await handle_get_contacts(client)

        assert len(result["contacts"]) == 2
        assert result["contacts"][0]["platform_id"] == "111"
        assert result["contacts"][0]["display_name"] == "Alice Wang"
        assert result["contacts"][1]["platform_id"] == "222"
        assert result["contacts"][1]["display_name"] == "Bob"

    async def test_empty_contacts(self):
        result = await handle_get_contacts(make_contacts_client([]))
        assert result["contacts"] == []

    async def test_uses_the_raw_request_not_a_client_method(self):
        # TelegramClient.get_contacts does not exist on 1.44.0, so the old call
        # raised AttributeError on every cold start. The mock in the tests above
        # answered a method the real client never had, which is exactly why this
        # stayed broken while the suite was green.
        from telethon.tl.functions.contacts import GetContactsRequest

        client = make_contacts_client([make_user(111, "Alice")])
        await handle_get_contacts(client)

        request = client.call_args.args[0]
        assert isinstance(request, GetContactsRequest)

    async def test_contacts_not_modified_is_not_a_crash(self):
        # ContactsNotModified has no .users at all.
        client = AsyncMock(return_value=MagicMock(spec=[]))
        assert await handle_get_contacts(client) == {"contacts": []}


class TestGetChats:
    async def test_maps_dialog_types_correctly(self):
        client = MagicMock()
        client.get_dialogs = AsyncMock(return_value=[
            make_dialog(100, "Alice", "user"),
            make_dialog(200, "Work Group", "chat"),
            make_dialog(300, "Supergroup", "channel", megagroup=True),
        ])

        result = await handle_get_chats(client)

        assert len(result["chats"]) == 3
        assert result["chats"][0]["type"] == "direct"
        assert result["chats"][0]["platform_id"] == "100"
        assert result["chats"][1]["type"] == "group"
        assert result["chats"][2]["type"] == "group"

    async def test_skips_broadcast_channel(self):
        client = MagicMock()
        client.get_dialogs = AsyncMock(return_value=[
            make_dialog(100, "Alice", "user"),
            make_dialog(400, "News Channel", "channel", megagroup=False),
        ])

        result = await handle_get_chats(client)

        assert len(result["chats"]) == 1
        assert result["chats"][0]["platform_id"] == "100"

    async def test_includes_last_activity_at_ms_epoch(self):
        # protocol v0.7: the ordering signal is last_activity_at. It was named
        # last_message_at in v0.3, which core still accepts as a deprecated
        # alias — so sending the old name keeps working and keeps us behind.
        client = MagicMock()
        client.get_dialogs = AsyncMock(return_value=[
            make_dialog(100, "Alice", "user"),
        ])

        result = await handle_get_chats(client)

        assert result["chats"][0]["last_activity_at"] == 1700000000000
        assert "last_message_at" not in result["chats"][0]

    async def test_last_activity_at_is_none_when_dialog_has_no_date(self):
        client = MagicMock()
        dialog = make_dialog(100, "Alice", "user")
        dialog.date = None
        client.get_dialogs = AsyncMock(return_value=[dialog])

        result = await handle_get_chats(client)

        # None, not 0 — core must be able to tell "no signal" from "epoch 0".
        assert result["chats"][0]["last_activity_at"] is None


class TestBackfill:
    async def test_converts_messages_to_events(self):
        client = MagicMock()

        msg = MagicMock()
        msg.id = 42
        msg.text = "Hello world"
        msg.date.timestamp.return_value = 1700000000
        msg.sender_id = 111
        msg.chat_id = 100
        msg.photo = None
        msg.video = None
        msg.sticker = None
        msg.document = None
        msg.action = None

        sender = MagicMock()
        sender.first_name = "Alice"
        sender.last_name = ""
        msg.get_sender = AsyncMock(return_value=sender)

        chat_entity = MagicMock()
        from telethon.tl.types import User
        chat_entity.__class__ = User

        client.get_messages = AsyncMock(return_value=[msg])
        client.get_entity = AsyncMock(return_value=chat_entity)

        result = await handle_backfill(client, {"chat_id": "100", "before_timestamp": 1700000001000, "count": 50})

        assert len(result["events"]) == 1
        evt = result["events"][0]
        assert evt["platform_message_id"] == "42"
        assert evt["content"]["type"] == "text"
        assert evt["content"]["text"] == "Hello world"
        assert evt["sender"]["platform_id"] == "111"
        assert evt["timestamp"] == 1700000000000

    async def test_returns_has_more(self):
        client = MagicMock()

        msgs = []
        for i in range(50):
            msg = MagicMock()
            msg.id = i
            msg.text = f"msg {i}"
            msg.date.timestamp.return_value = 1700000000 - i
            msg.sender_id = 111
            msg.chat_id = 100
            msg.photo = None
            msg.video = None
            msg.sticker = None
            msg.document = None
            msg.action = None
            sender = MagicMock()
            sender.first_name = "Alice"
            sender.last_name = ""
            msg.get_sender = AsyncMock(return_value=sender)
            msgs.append(msg)

        chat_entity = MagicMock()
        from telethon.tl.types import User
        chat_entity.__class__ = User

        client.get_messages = AsyncMock(return_value=msgs)
        client.get_entity = AsyncMock(return_value=chat_entity)

        result = await handle_backfill(client, {"chat_id": "100", "before_timestamp": 1700000001000, "count": 50})

        assert result["has_more"] is True

    async def test_uses_offset_id_when_before_message_id_given(self):
        client = MagicMock()
        chat_entity = MagicMock()
        from telethon.tl.types import User
        chat_entity.__class__ = User
        client.get_messages = AsyncMock(return_value=[])
        client.get_entity = AsyncMock(return_value=chat_entity)

        await handle_backfill(client, {
            "chat_id": "100",
            "before_timestamp": 1700000001000,
            "before_message_id": "4242",
            "count": 50,
        })

        kwargs = client.get_messages.call_args.kwargs
        assert kwargs["offset_id"] == 4242
        # 冗餘的 offset_date 不傳（兩者指向同一則訊息，少一個參數少一個出錯面）
        assert kwargs.get("offset_date") is None

    async def test_falls_back_to_offset_date_without_before_message_id(self):
        client = MagicMock()
        chat_entity = MagicMock()
        from telethon.tl.types import User
        chat_entity.__class__ = User
        client.get_messages = AsyncMock(return_value=[])
        client.get_entity = AsyncMock(return_value=chat_entity)

        await handle_backfill(client, {
            "chat_id": "100",
            "before_timestamp": 1700000001000,
            "count": 50,
        })

        kwargs = client.get_messages.call_args.kwargs
        assert kwargs["offset_date"] is not None
        assert not kwargs.get("offset_id")

    async def test_direct_backfill_populates_the_index(self):
        # Without this, only messages sent since the last daemon start could be
        # un-sent: the live path indexes those, and every older DM would miss.
        index = SpyIndex()
        client = make_backfill_client([make_message(1), make_message(2)])

        await handle_backfill(client, {"chat_id": "100", "count": 50}, index)

        assert index.puts == [(1, 100), (2, 100)]

    async def test_group_backfill_does_not_populate_the_index(self):
        index = SpyIndex()
        client = make_backfill_client([make_message(1, chat_id=-100)], entity_type="chat")

        await handle_backfill(client, {"chat_id": "-100", "count": 50}, index)

        assert index.puts == []

    async def test_backfill_without_index_still_works(self):
        # core calls backfill before connect_background has built the index on a
        # cold start; that must degrade to "no indexing", not to a crash.
        client = make_backfill_client([make_message(1)])

        result = await handle_backfill(client, {"chat_id": "100", "count": 50})

        assert len(result["events"]) == 1


class TestSendMessage:
    async def test_sends_and_returns_result(self):
        client = MagicMock()
        sent = MagicMock()
        sent.id = 99
        sent.date.timestamp.return_value = 1700000000
        client.send_message = AsyncMock(return_value=sent)

        result = await handle_send_message(client, {
            "chat_id": "12345",
            "content": {"type": "text", "text": "hello"},
        })

        assert result["message_id"] == "99"
        assert result["timestamp"] == 1700000000000
        client.send_message.assert_called_once_with(12345, "hello")

    async def test_raw_platform_id(self):
        client = MagicMock()
        sent = MagicMock()
        sent.id = 1
        sent.date.timestamp.return_value = 1700000000
        client.send_message = AsyncMock(return_value=sent)

        await handle_send_message(client, {
            "chat_id": "67890",
            "content": {"type": "text", "text": "test"},
        })

        client.send_message.assert_called_once_with(67890, "test")

    async def test_entity_not_found(self):
        client = MagicMock()
        client.send_message = AsyncMock(side_effect=ValueError("Could not find the input entity"))

        try:
            await handle_send_message(client, {
                "chat_id": "99999",
                "content": {"type": "text", "text": "test"},
            })
            assert False, "Should have raised"
        except Exception as e:
            assert "not found" in str(e).lower() or "entity" in str(e).lower()
