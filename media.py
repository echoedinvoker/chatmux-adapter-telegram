"""Media routing and the get_media RPC handler (protocol v0.8).

Telegram has no unauthenticated public media URL, so core can never fetch bytes
itself — it always calls this adapter's get_media. And because this adapter never
sends `raw` on its events (Telethon objects have circular references), the only
handles we get are chat_id + platform_message_id. Re-fetching the message from
those two is the designed path, not a workaround.
"""

import base64
import sys

from telethon.tl.types import MessageEmpty

# Sticker mime whitelist. Stickers are the one media kind where "we got bytes" is
# not the same as "the consumer can render it": chat.nvim hands the bytes to
# image.nvim, which draws static rasters only. A Lottie (.tgs) or WebM sticker
# would download fine and then render as garbage — worse than showing nothing
# (R3). So stickers are opt-in by mime, and anything unrecognised (including a
# missing mime) falls to the conservative side.
#
# telethon/utils.py:37,54 registers 'image/webp' for .webp and
# 'application/x-tgsticker' for .tgs, so the strings below are library facts,
# not guesses.
STATIC_STICKER_MIMES = frozenset({"image/webp", "image/png", "image/jpeg"})


def media_route(msg) -> str:
    """Decide which path a message takes: "download" / "unsupported_type" / "gone".

    Pure — touches no network. Routing is split out from fetching on purpose: a
    misrouted message fails exactly like a network failure does, and the two are
    only tellable apart if routing can be tested on its own.
    """
    # get_messages(ids=<int>) returns None for a message that no longer exists;
    # MessageEmpty is converted to None inside _IDsIter before it ever reaches us
    # (telethon/client/messages.py:331-337), so the isinstance check below is
    # belt-and-braces for direct callers, not a reachable branch via get_messages.
    if msg is None or isinstance(msg, MessageEmpty):
        return "gone"

    file = getattr(msg, "file", None)
    mime = getattr(file, "mime_type", None) if file is not None else None

    # Sticker must be checked before document: msg.sticker is a filtered view of
    # msg.document (telethon/tl/custom/message.py), so both are truthy for one
    # sticker message. Testing document first would route .tgs to "download".
    if getattr(msg, "sticker", None):
        return "download" if mime in STATIC_STICKER_MIMES else "unsupported_type"

    if getattr(msg, "photo", None) or getattr(msg, "video", None) or getattr(msg, "document", None):
        return "download"

    return "unsupported_type"


async def handle_get_media(client, params) -> dict:
    """Answer core's get_media: fetch the message again and return its bytes.

    The two failure vocabularies are not interchangeable. An `unavailable`
    result is a *successful* response meaning "asking again won't help", and
    core remembers it forever. Raising means "this attempt failed", and core
    writes a 24h TTL negative cache instead. So only the cases we are certain
    about — the message is gone, the type has no fetchable media, the download
    came back empty — answer `unavailable`. Anything unexpected (a dropped
    connection, a FloodWait, a session hiccup) is left to propagate: hiding a
    photo that is still there, permanently and with no way back short of
    editing negative.json by hand, is the worse of the two mistakes.
    """
    # params["raw"] is always None here: this adapter never sends `raw` on its
    # events. chat_id + platform_message_id is all we get, and all we need.
    chat_id = int(params["chat_id"])
    msg_id = int(params["platform_message_id"])

    msg = await client.get_messages(chat_id, ids=msg_id)

    route = media_route(msg)
    if route != "download":
        return {"unavailable": route}

    data = await client.download_media(msg, file=bytes)
    # download_media is `str | bytes | None`; `not data` covers both the
    # None and the empty-bytes case without a TypeError.
    if not data:
        print(
            f"[telegram] get_media: empty download for {chat_id}/{msg_id}, reporting gone",
            file=sys.stderr,
        )
        return {"unavailable": "gone"}

    file = getattr(msg, "file", None)
    result = {
        "bytes_base64": base64.b64encode(data).decode("ascii"),
        "mime": (getattr(file, "mime_type", None) if file is not None else None)
        or "application/octet-stream",
    }
    file_name = getattr(file, "name", None) if file is not None else None
    if file_name:
        result["file_name"] = file_name
    return result
