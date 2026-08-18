"""chatmux Telegram adapter — MTProto user session via Telethon."""

import asyncio
import sys

from responder import Responder
from auth import create_client, interactive_auth
from connection import run_connection_supervisor
from handlers import handle_get_contacts, handle_get_chats, handle_backfill, handle_send_message, handle_get_self
from media import handle_get_media
from dm_index import DmIndex


async def run_adapter():
    loop = asyncio.get_event_loop()
    reader = asyncio.StreamReader()
    protocol = asyncio.StreamReaderProtocol(reader)
    await loop.connect_read_pipe(lambda: protocol, sys.stdin)

    responder = Responder(reader)
    client = None
    data_dir = None
    index = None

    async def handle_initialize(params):
        nonlocal client, data_dir
        data_dir = params.get("data_dir", "")

        async def connect_background():
            nonlocal client, index
            try:
                # Retrying, and saying "reconnecting" while it retries, both
                # belong to the supervisor now. Returning None means it stopped
                # on purpose (not authorized) and has already said so.
                client = await run_connection_supervisor(
                    create_client=lambda: create_client(data_dir),
                    notify=responder.notify,
                    sleep=asyncio.sleep,
                )
                if client is None:
                    return

                me = await client.get_me()
                print(f"[telegram] connected as {me.first_name} (id={me.id})", file=sys.stderr)

                index = DmIndex(data_dir)

                from events import register_event_handlers
                register_event_handlers(client, responder, index)
            except Exception as e:
                print(f"[telegram] connection failed: {e}", file=sys.stderr)
                responder.notify("error", {"severity": "fatal", "message": str(e)})

        asyncio.create_task(connect_background())

        return {
            "platform": "telegram",
            "supported_events": ["message", "edit", "unsend"],
            "can_send": True,
            "can_backfill": True,
            "platform_rate_limits": {
                "send": {"max": 20, "window_seconds": 60},
            },
        }

    async def handle_shutdown(params):
        if client and client.is_connected():
            await client.disconnect()
        return {}

    async def handle_contacts(params):
        return await handle_get_contacts(client)

    async def handle_chats(params):
        return await handle_get_chats(client)

    async def handle_backfill_req(params):
        return await handle_backfill(client, params, index)

    responder.on_request("initialize", handle_initialize)
    responder.on_request("shutdown", handle_shutdown)
    responder.on_request("get_contacts", handle_contacts)
    responder.on_request("get_chats", handle_chats)
    responder.on_request("backfill", handle_backfill_req)

    async def handle_send(params):
        return await handle_send_message(client, params)

    responder.on_request("send_message", handle_send)

    async def handle_self(params):
        return await handle_get_self(client)

    responder.on_request("get_self", handle_self)

    async def handle_media(params):
        return await handle_get_media(client, params)

    responder.on_request("get_media", handle_media)

    await responder.run()


def main():
    if "--auth" in sys.argv:
        asyncio.run(interactive_auth())
    else:
        asyncio.run(run_adapter())


if __name__ == "__main__":
    main()
