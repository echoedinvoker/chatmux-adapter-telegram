# chatmux-adapter-telegram

Telegram adapter for chatmux. Communicates with chatmux core via stdio JSON-RPC.

## Architecture

- `main.py` — entry point: asyncio event loop + JSON-RPC responder + Telethon client
- `responder.py` — JSON-RPC over stdin/stdout (asyncio-based)
- `auth.py` — Telethon MTProto authentication
- `handlers.py` — RPC request handlers (get_contacts, get_chats, backfill, send_message)
- `events.py` — Telethon event → chatmux Event conversion

## Protocol contract

Follow `~/Documents/chatmux/docs/adapter-protocol.md` (v0.2). This adapter contributed most of the v0.2 protocol changes — see `protocol-gaps.md` for the full audit.

Key v0.2 rules:
- `chat_id` in core→adapter requests is raw `platform_id` (no `platform:` prefix)
- `raw` field in events is optional (Telethon objects have circular refs)
- `get_message_boxes` is optional (this adapter supports it but could drop it)

## Testing

```bash
.venv/bin/pytest          # unit tests
.venv/bin/pytest -v       # verbose
```

## Important

- Never commit `.session` files or `.env`
- `sys.stdout.reconfigure(line_buffering=True)` at module top level
- Use asyncio StreamReader for stdin (not blocking `for line in sys.stdin`)
