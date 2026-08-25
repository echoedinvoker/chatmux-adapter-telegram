"""Telethon MTProto authentication for chatmux Telegram adapter."""

import os
import sys
from pathlib import Path
from telethon import TelegramClient


def get_session_path(data_dir: str) -> str:
    session_dir = Path(data_dir) / "adapters" / "telegram"
    session_dir.mkdir(parents=True, exist_ok=True)
    return str(session_dir / "chatmux")


def get_credentials() -> tuple[int, str]:
    api_id = os.environ.get("TELEGRAM_API_ID")
    api_hash = os.environ.get("TELEGRAM_API_HASH")
    if not api_id or not api_hash:
        print("TELEGRAM_API_ID and TELEGRAM_API_HASH must be set", file=sys.stderr)
        sys.exit(1)
    return int(api_id), api_hash


def create_client(data_dir: str) -> TelegramClient:
    api_id, api_hash = get_credentials()
    session_path = get_session_path(data_dir)
    # These are telethon's own defaults, written down on purpose.
    #
    # `connection_retries` must stay finite. Setting it to None makes telethon
    # retry forever, which sounds sturdier and is in fact how the adapter goes
    # blind: measured against telethon 1.44.0, `is_connected()` then stays True
    # through a 90-second outage and never reports anything at all. The adapter
    # learns the connection died precisely because telethon gives up saying so.
    # Tolerance for a slow wake-up comes from the liveness supervisor instead,
    # which retries with a growing backoff and no limit.
    return TelegramClient(
        session_path,
        api_id,
        api_hash,
        connection_retries=5,
        retry_delay=1,
        auto_reconnect=True,
    )


async def interactive_auth():
    """Run interactive auth flow (--auth mode). Uses CHATMUX_DATA_DIR."""
    data_dir = os.environ.get(
        "CHATMUX_DATA_DIR",
        os.path.join(os.environ.get("HOME", "~"), ".local/share/chatmux"),
    )
    client = create_client(data_dir)
    await client.start()
    me = await client.get_me()
    print(f"Logged in as {me.first_name} (id={me.id})", file=sys.stderr)
    await client.disconnect()
