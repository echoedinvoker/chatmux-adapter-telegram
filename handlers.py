"""RPC request handlers for chatmux Telegram adapter."""

import asyncio
from datetime import datetime, timezone
from telethon.tl import functions
from telethon.tl.types import User, Chat, Channel
from events import message_to_event


async def handle_get_contacts(client):
    # TelegramClient has no get_contacts method — the friendly wrapper other
    # Telethon calls have does not exist for this one, so the raw request is
    # the API. The old call raised AttributeError on every cold start; core
    # logged it and moved on, which is why it went unnoticed.
    # hash=0 asks for the full list rather than a diff.
    result = await client(functions.contacts.GetContactsRequest(hash=0))
    contacts = []
    # ContactsNotModified carries no users; only Contacts does.
    for user in getattr(result, "users", []):
        name_parts = [user.first_name or ""]
        if user.last_name:
            name_parts.append(user.last_name)
        contacts.append({
            "platform_id": str(user.id),
            "display_name": " ".join(name_parts).strip(),
            "avatar_url": None,
        })
    return {"contacts": contacts}


async def handle_get_chats(client):
    dialogs = await client.get_dialogs()
    chats = []
    for dialog in dialogs:
        entity = dialog.entity
        if isinstance(entity, Channel) and not entity.megagroup:
            continue

        if isinstance(entity, User):
            chat_type = "direct"
        else:
            chat_type = "group"

        chats.append({
            "platform_id": str(dialog.id),
            "type": chat_type,
            "name": dialog.name,
            # protocol v0.7 ordering signal for core's cold-start backfill.
            # Named last_message_at in v0.3; core still accepts that as a
            # deprecated alias, which is why sending the old name looked fine.
            # None (not 0) when absent, so core can tell "no signal" apart
            # from a real epoch-0 timestamp.
            "last_activity_at": (
                int(dialog.date.timestamp() * 1000) if dialog.date else None
            ),
        })
    return {"chats": chats}


async def handle_send_message(client, params):
    chat_id = int(params["chat_id"])
    text = params["content"]["text"]

    sent = await client.send_message(chat_id, text)
    return {
        "message_id": str(sent.id),
        "timestamp": int(sent.date.timestamp() * 1000),
    }


async def handle_get_self(client):
    me = await client.get_me()
    parts = [me.first_name or ""]
    if me.last_name:
        parts.append(me.last_name)
    return {"platform_id": str(me.id), "display_name": " ".join(parts).strip()}


async def handle_backfill(client, params, index=None):
    chat_id = int(params["chat_id"])
    before_timestamp = params.get("before_timestamp")
    before_message_id = params.get("before_message_id")
    count = params.get("count", 50)

    # protocol v0.6: offset_id 比 offset_date 精準（同秒多訊息不會漏）。
    # 兩者指向同一則訊息，所以有 offset_id 時不再傳冗餘的 offset_date。
    offset_id = int(before_message_id) if before_message_id else 0
    offset_date = None
    if not offset_id and before_timestamp:
        offset_date = datetime.fromtimestamp(before_timestamp / 1000, tz=timezone.utc)

    try:
        chat_entity = await client.get_entity(chat_id)
    except Exception:
        return {"events": [], "has_more": False, "oldest_timestamp": None}

    if isinstance(chat_entity, User):
        chat_type = "direct"
    else:
        chat_type = "group"

    messages = await client.get_messages(
        chat_id, limit=count, offset_id=offset_id, offset_date=offset_date
    )

    # History counts too: the live path only indexes DMs seen since this daemon
    # started, so without this every older message would miss the index and its
    # deletion would still be dropped. index is None on a cold start, before
    # connect_background has built it.
    if index is not None and chat_type == "direct":
        index.put_many([(m.id, chat_id) for m in messages])

    events = []
    for msg in messages:
        evt = await message_to_event(msg, chat_type)
        if evt:
            events.append(evt)

    has_more = len(messages) >= count

    oldest_timestamp = None
    if events:
        oldest_timestamp = min(e["timestamp"] for e in events)

    return {
        "events": events,
        "has_more": has_more,
        "oldest_timestamp": oldest_timestamp,
    }
