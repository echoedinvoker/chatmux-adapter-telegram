"""Persistent index of DM message_id -> chat_id.

Telegram's MessageDeleted event carries no peer for direct messages. core
requires chat.platform_id on every event, including unsend, so those deletions
were logged and dropped — a message you deleted stayed on screen forever.

Rather than relax that rule in core, the adapter remembers where its own DM
messages came from. Only DMs are indexed: group deletions already carry a peer,
so indexing them would grow the table for nothing.

The file is separate from the Telethon session on purpose. The session has
Telethon's own schema and is not ours to write into; this one can be deleted
and rebuilt at any time, at the cost of re-accumulating the index.
"""

import sqlite3
from pathlib import Path

from auth import get_session_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS dm_messages (
  message_id INTEGER PRIMARY KEY,
  chat_id    INTEGER NOT NULL
)
"""


class DmIndex:
    def __init__(self, data_dir: str):
        # get_session_path is called, not imitated: its mkdir is the only thing
        # that creates adapters/telegram/, and sqlite3.connect fails outright
        # when the parent directory is missing.
        self._path = Path(get_session_path(data_dir)).parent / "dm-index.db"
        with self._connect() as conn:
            conn.execute(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._path)

    def put(self, message_id: int, chat_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO dm_messages (message_id, chat_id) VALUES (?, ?) "
                "ON CONFLICT(message_id) DO UPDATE SET chat_id = excluded.chat_id",
                (int(message_id), int(chat_id)),
            )

    def put_many(self, rows) -> None:
        rows = [(int(mid), int(cid)) for mid, cid in rows]
        if not rows:
            return
        with self._connect() as conn:
            conn.executemany(
                "INSERT INTO dm_messages (message_id, chat_id) VALUES (?, ?) "
                "ON CONFLICT(message_id) DO UPDATE SET chat_id = excluded.chat_id",
                rows,
            )

    def get(self, message_id: int) -> int | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT chat_id FROM dm_messages WHERE message_id = ?",
                (int(message_id),),
            ).fetchone()
        return row[0] if row else None
