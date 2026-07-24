# chatmux-adapter-telegram

Telegram adapter for [chatmux](https://github.com/user/chatmux) — reads and sends Telegram messages via MTProto user session (Telethon).

## Setup

```bash
python -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

## First-time auth

```bash
TELEGRAM_API_ID=your_id TELEGRAM_API_HASH=your_hash \
  .venv/bin/python main.py --auth
```

Follow the interactive prompts (phone number → verification code). Session file is saved to `$CHATMUX_DATA_DIR/adapters/telegram/chatmux.session`.

## Usage with chatmux

Add to `$CHATMUX_DATA_DIR/adapters.json` — see `chatmux/config/adapters.example.json`.

## Account risk

This adapter uses MTProto user sessions for automation. Telegram may flag automated activity with `FloodWaitError` or session revocation. Rate limiting via chatmux SafetyRail is the first line of defense. Use at your own risk.

## Tests

```bash
.venv/bin/pytest
```
