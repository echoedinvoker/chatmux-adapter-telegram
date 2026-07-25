# chatmux-adapter-telegram

Telegram adapter for chatmux. Communicates with chatmux core via stdio JSON-RPC.

## Architecture

- `main.py` — entry point: asyncio event loop + JSON-RPC responder + Telethon client
- `responder.py` — JSON-RPC over stdin/stdout (asyncio-based)
- `auth.py` — Telethon MTProto authentication
- `handlers.py` — RPC request handlers (get_contacts, get_chats, backfill, send_message)
- `events.py` — Telethon event → chatmux Event conversion

## Protocol contract

Follow `~/Documents/chatmux/docs/adapter-protocol.md` (v0.3). This adapter contributed most of the v0.2 protocol changes — see `docs/internal/protocol-gaps.md` for the full audit and the v0.3 write-back of what actually shipped.

Key rules:
- `chat_id` in core→adapter requests is raw `platform_id` (no `platform:` prefix)
- `raw` field in events is optional (Telethon objects have circular refs)
- `get_message_boxes` is optional and **this adapter does not implement it** — the
  responder answers `-32601` and core skips the step. It was a second wrapper around
  `get_dialogs()`, i.e. the same source as our own `get_chats`. Do not re-add it.
- `get_chats` returns optional `last_message_at` (ms epoch, v0.3). This is core's only
  backfill ordering signal now that `get_message_boxes` is gone — drop it and cold-start
  ordering silently degrades to arbitrary. Return `None`, never `0`, when unknown.

## Testing

```bash
.venv/bin/pytest          # unit tests
.venv/bin/pytest -v       # verbose
```

## Important

- Never commit `.session` files or `.env`
- `sys.stdout.reconfigure(line_buffering=True)` at module top level
- Use asyncio StreamReader for stdin (not blocking `for line in sys.stdin`)
