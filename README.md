# chatmux-adapter-telegram

Telegram adapter for [chatmux](https://github.com/echoedinvoker/chatmux) — reads and sends Telegram messages via MTProto user session (Telethon).

This is a **child process of the chatmux daemon**, not a standalone program. It speaks the
[adapter protocol](https://github.com/echoedinvoker/chatmux/blob/master/docs/adapter-protocol.md)
(stdio JSON-RPC) and has no UI of its own. To read your Telegram messages in an editor, pair it
with a consumer such as [chat.nvim](https://github.com/echoedinvoker/chat.nvim).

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

## Tests

```bash
.venv/bin/pytest
```

## ⚠️ Account Risk Warning

This adapter logs in as **you**, not as a bot.

It uses a **MTProto user session** via Telethon — the same protocol the official Telegram clients
use — authenticated with your own phone number. This is **not** the Telegram Bot API. The
practical consequences:

- **Telegram's Terms of Service restrict automated use of user accounts.** Running automation on a
  user session may violate them. Your account may be rate-limited, temporarily restricted, or
  **permanently banned**, and Telegram bans are not reliably appealable.
- **The session has your full account authority** — it can read every chat you can read and send
  as you, including to people who have no idea a program is involved.
- **Telegram will push back on automated traffic.** Expect `FloodWaitError` and, in the worse case,
  session revocation. chatmux's SafetyRail rate-limits sends as a first line of defense, but it
  cannot make user-session automation sanctioned.

Prefer the [Bot API](https://core.telegram.org/bots/api) if your use case allows it. This adapter
exists for the case it does not: reading *your own* existing conversations, which a bot cannot do.

**Use at your own risk.**

## ⚠️ Legal Disclaimer

This software is provided "as is", without warranty of any kind. The author is not responsible for
any consequences of using it, including but not limited to account restrictions, account loss, data
loss, or violations of third-party terms of service.

This is a personal tool for personal use. Do not use it for spam, harassment, unauthorized access
to others' messages, or any illegal activity.

## 🔒 Privacy Disclosure

- The Telethon session file is written to
  `$CHATMUX_DATA_DIR/adapters/telegram/chatmux.session`. **It is a credential** — anyone holding it
  can act as your Telegram account without your phone or password. Do not commit it, sync it, or
  share it. Revoke it from Telegram under Settings → Devices if it leaks.
- `TELEGRAM_API_ID` / `TELEGRAM_API_HASH` identify your registered application. Pass them via
  environment variables; do not hard-code them into files you publish.
- Message content this adapter reads is handed to the chatmux daemon, which stores it **in
  plaintext** on your local machine. See chatmux's privacy disclosure for what lands on disk.

## License

MIT
