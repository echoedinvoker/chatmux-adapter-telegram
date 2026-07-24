"""RPC request handlers for chatmux Telegram adapter."""

import asyncio
from datetime import datetime, timezone
from telethon.tl.types import User, Chat, Channel
from events import message_to_event


async def handle_get_contacts(client):
    result = await client.get_contacts()
    contacts = []
    for user in result.users:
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
        })
    return {"chats": chats}


async def handle_get_message_boxes(client):
    dialogs = await client.get_dialogs()
    boxes = []
    for dialog in dialogs:
        entity = dialog.entity
        if isinstance(entity, Channel) and not entity.megagroup:
            continue

        boxes.append({
            "id": str(dialog.id),
            "lastDeliveredTime": int(dialog.date.timestamp() * 1000),
        })
    return boxes


async def handle_send_message(client, params):
    chat_id_raw = params["chat_id"]
    if ":" in chat_id_raw:
        chat_id_raw = chat_id_raw.split(":", 1)[1]
    chat_id = int(chat_id_raw)
    text = params["content"]["text"]

    sent = await client.send_message(chat_id, text)
    return {
        "message_id": str(sent.id),
        "timestamp": int(sent.date.timestamp() * 1000),
    }


async def handle_backfill(client, params):
    chat_id = int(params["chat_id"])
    before_timestamp = params.get("before_timestamp")
    count = params.get("count", 50)

    offset_date = None
    if before_timestamp:
        offset_date = datetime.fromtimestamp(before_timestamp / 1000, tz=timezone.utc)

    try:
        chat_entity = await client.get_entity(chat_id)
    except Exception:
        return {"events": [], "has_more": False, "oldest_timestamp": None}

    if isinstance(chat_entity, User):
        chat_type = "direct"
    else:
        chat_type = "group"

    messages = await client.get_messages(chat_id, limit=count, offset_date=offset_date)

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
