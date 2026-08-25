"""chatmux Telegram adapter — MTProto user session via Telethon."""

import asyncio
import sys

from responder import Responder
from auth import create_client, interactive_auth
from connection import run_connection_lifecycle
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
    lifecycle_task = None

    def report_if_the_watcher_died(task):
        """Nothing awaits this task, so without this its death is invisible.

        A watcher that dies quietly is the bug this adapter already had once:
        the process stays up, the daemon keeps believing the last thing it was
        told, and nobody finds out until someone notices a chat has gone quiet.
        """
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            print(f"[telegram] connection watcher stopped: {exc}", file=sys.stderr)
            responder.notify("status", {"state": "reconnecting"})
            responder.notify("error", {
                "severity": "fatal",
                "message": f"Connection watcher stopped: {exc}",
            })

    async def handle_initialize(params):
        nonlocal client, data_dir, lifecycle_task
        data_dir = params.get("data_dir", "")

        async def on_connected(connected_client):
            nonlocal client, index
            client = connected_client

            me = await client.get_me()
            print(f"[telegram] connected as {me.first_name} (id={me.id})", file=sys.stderr)

            index = DmIndex(data_dir)

            from events import register_event_handlers
            register_event_handlers(client, responder, index)

        async def connect_background():
            try:
                # Retrying, and saying "reconnecting" while it retries, both
                # belong to the supervisor now. Returning None means it stopped
                # on purpose (not authorized) and has already said so.
                await run_connection_lifecycle(
                    create_client=lambda: create_client(data_dir),
                    notify=responder.notify,
                    sleep=asyncio.sleep,
                    on_connected=on_connected,
                )
            except Exception as e:
                print(f"[telegram] connection failed: {e}", file=sys.stderr)
                responder.notify("error", {"severity": "fatal", "message": str(e)})

        lifecycle_task = asyncio.create_task(connect_background())
        lifecycle_task.add_done_callback(report_if_the_watcher_died)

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
        # Stop the watcher first. Disconnecting while it is still polling would
        # look exactly like an outage to it, and it would dutifully reconnect
        # the session the daemon just asked us to close.
        if lifecycle_task is not None and not lifecycle_task.done():
            lifecycle_task.cancel()
            try:
                await lifecycle_task
            except asyncio.CancelledError:
                pass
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
