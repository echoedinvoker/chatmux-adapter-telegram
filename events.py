"""Telethon event → chatmux Event conversion + event handler registration."""

from telethon import events as tg_events
from telethon.tl.types import User, MessageService


async def message_to_event(msg, chat_type="direct"):
    """Convert a Telethon Message to a chatmux protocol Event dict."""
    if isinstance(msg, MessageService):
        action_name = type(msg.action).__name__ if msg.action else "unknown"
        content = {"type": "text", "text": f"[系統：{action_name}]"}
    elif msg.photo:
        content = {"type": "image", "media_url": None}
    elif msg.video:
        content = {"type": "video", "media_url": None}
    elif msg.sticker:
        content = {"type": "sticker", "sticker_id": str(msg.sticker.id)}
    elif msg.document:
        file_name = None
        if msg.file:
            file_name = msg.file.name
        content = {"type": "file", "file_name": file_name}
    elif msg.text:
        content = {"type": "text", "text": msg.text}
    else:
        content = {"type": "text", "text": ""}

    # A media message can carry a caption, and until now we dropped it. Only
    # attach it when there is one: assigning unconditionally would turn the
    # content_text of every existing caption-less image row from NULL into an
    # empty string, changing what stored queries and FTS see for 2000+ rows to
    # record something that was never said.
    if content["type"] != "text" and msg.text:
        content["text"] = msg.text

    sender_name = ""
    try:
        sender = await msg.get_sender()
        if sender:
            parts = [getattr(sender, "first_name", "") or ""]
            last = getattr(sender, "last_name", "") or ""
            if last:
                parts.append(last)
            sender_name = " ".join(parts).strip()
    except Exception:
        pass

    return {
        "type": "message",
        "platform": "telegram",
        "chat": {
            "platform_id": str(msg.chat_id),
            "type": chat_type,
        },
        "sender": {
            "platform_id": str(msg.sender_id) if msg.sender_id else "unknown",
            "display_name": sender_name,
        },
        "content": content,
        "platform_message_id": str(msg.id),
        "timestamp": int(msg.date.timestamp() * 1000),
    }


def register_event_handlers(client, responder, index):
    """Register Telethon event handlers that forward to chatmux responder.

    `index` is a DmIndex: MessageDeleted carries no peer for direct messages, so
    every DM we see is recorded here in order to answer "which chat was that?"
    when the deletion arrives.
    """
    import sys
    from telethon.tl.types import Channel

    @client.on(tg_events.NewMessage)
    async def on_new_message(event):
        msg = event.message
        chat = await event.get_chat()
        if isinstance(chat, User):
            chat_type = "direct"
        elif isinstance(chat, Channel) and not chat.megagroup:
            return
        else:
            chat_type = "group"

        if chat_type == "direct":
            # Only DMs: a group deletion already tells us its peer.
            index.put(msg.id, msg.chat_id)

        evt = await message_to_event(msg, chat_type)
        if evt:
            responder.notify("event", evt)
            print(f"[telegram] event: {evt['content']['type']} from {evt['sender']['display_name']}", file=sys.stderr)

    @client.on(tg_events.MessageEdited)
    async def on_message_edited(event):
        msg = event.message

        # message_to_event does str(msg.chat_id) with no guard, so a None here would
        # fabricate a chat literally named "None".
        if msg.chat_id is None:
            print(f"[telegram] WARN: edit event without chat_id for msg {msg.id}, skipping", file=sys.stderr)
            return

        chat = await event.get_chat()
        if isinstance(chat, User):
            chat_type = "direct"
        elif isinstance(chat, Channel) and not chat.megagroup:
            return
        else:
            chat_type = "group"

        evt = await message_to_event(msg, chat_type)
        # core requires content.text to be a string on an edit, and a caption
        # that was cleared is exactly the case where there is no text to send.
        # Default it rather than dropping the event: the content type stays
        # whatever it was, so the edit changes the caption without disturbing
        # the media the consumer already has.
        evt["content"].setdefault("text", "")

        evt["type"] = "edit"
        # Milliseconds, converted at the adapter boundary — core must never guess the unit.
        edit_date = msg.edit_date or msg.date
        evt["timestamp"] = int(edit_date.timestamp() * 1000)

        responder.notify("event", evt)
        print(f"[telegram] edit: message {msg.id} updated", file=sys.stderr)

    @client.on(tg_events.MessageDeleted)
    async def on_message_deleted(event):
        for msg_id in event.deleted_ids:
            chat_id = event.chat_id
            if chat_id is None:
                # Telegram omits the peer on direct-message deletions. The
                # event's own peer always wins when present; only when it is
                # missing do we ask what we recorded when the message arrived.
                chat_id = index.get(msg_id)
            if chat_id is None:
                # Covers messages sent before this index existed, and DMs never
                # seen by the live or backfill path. Guessing a chat would
                # retract someone else's message, so a miss stays a miss.
                print(
                    f"[telegram] WARN: delete event without chat_id for msg {msg_id} "
                    f"and no DM index entry, skipping",
                    file=sys.stderr,
                )
                continue

            responder.notify("event", {
                "type": "unsend",
                "platform": "telegram",
                "chat": {"platform_id": str(chat_id)},
                "content": {"message_id": str(msg_id)},
                "platform_message_id": str(msg_id),
                "timestamp": 0,
            })
