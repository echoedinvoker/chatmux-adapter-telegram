# chatmux-adapter-telegram

Telegram adapter for chatmux. Communicates with chatmux core via stdio JSON-RPC.

## Architecture

- `main.py` — entry point: asyncio event loop + JSON-RPC responder + Telethon client
- `responder.py` — JSON-RPC over stdin/stdout (asyncio-based)
- `auth.py` — Telethon MTProto authentication
- `handlers.py` — RPC request handlers (get_contacts, get_chats, backfill, send_message)
- `events.py` — Telethon event → chatmux Event conversion
- `media.py` — media routing + the `get_media` handler (protocol v0.8)
- `dm_index.py` — persistent DM `message_id` → `chat_id` index, so direct-message
  deletions can be reported at all

## Protocol contract

Follow `~/Documents/chatmux/docs/adapter-protocol.md` (v0.8). This adapter contributed most of the v0.2 protocol changes — see `docs/internal/protocol-gaps.md` for the full audit and the v0.3 write-back of what actually shipped.

Key rules:
- `chat_id` in core→adapter requests is raw `platform_id` (no `platform:` prefix)
- `raw` field in events is optional (Telethon objects have circular refs)
- `get_message_boxes` is optional and **this adapter does not implement it** — the
  responder answers `-32601` and core skips the step. It was a second wrapper around
  `get_dialogs()`, i.e. the same source as our own `get_chats`. Do not re-add it.
- `get_chats` returns optional `last_activity_at` (ms epoch, v0.7). This is core's only
  backfill ordering signal now that `get_message_boxes` is gone — drop it and cold-start
  ordering silently degrades to arbitrary. Return `None`, never `0`, when unknown.
  It was called `last_message_at` in v0.3 and core still accepts that as a deprecated
  alias, which is why sending the old name looked fine while being two versions behind.
- **`get_media` never receives a usable `raw`.** This adapter omits `raw` on its events,
  so core sends back `null` and the only handles are `chat_id` + `platform_message_id`.
  Re-fetching the message from those two is the designed path, not a workaround.
- **Failing to get media is answered, not raised — but only when we are certain.**
  `{"unavailable": ...}` is a *successful* response meaning "asking again won't help",
  and core remembers it forever: `gone` (platform no longer has it), `needs_key` (still
  there, we can't decrypt), `unsupported_type` (this kind has no fetchable media).
  Raising means "this attempt failed", and core writes a 24h TTL negative cache instead.
  Transient failures must raise: turning a dropped connection into `gone` hides a photo
  that is still there, permanently, with no way back short of editing negative.json.
- **Stickers are opt-in by mime, and unknown means no.** `msg.sticker` is a filtered view
  of `msg.document`, so both are truthy for one sticker and checking `document` first
  routes a Lottie `.tgs` to "download". Only `image/webp`, `image/png`, `image/jpeg` are
  fetched; `application/x-tgsticker`, `video/webm`, and any unrecognised or missing mime
  answer `unsupported_type`. Handing image.nvim bytes it renders as garbage is worse than
  showing nothing.

## Testing

```bash
.venv/bin/pytest          # unit tests
.venv/bin/pytest -v       # verbose
```

## Important

- Never commit `.session` files or `.env`
- `sys.stdout.reconfigure(line_buffering=True)` at module top level
- Use asyncio StreamReader for stdin (not blocking `for line in sys.stdin`)
