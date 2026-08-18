"""Connection supervision for the Telegram adapter (F77).

The bug this exists to remove: `connect_background()` wrapped one connect
attempt in a try/except, and on failure said "fatal" and returned. So when the
host woke from suspend before the network was back — 2026-08-18, 17:15 —
telethon exhausted its own five retries, raised, and the adapter sat there
alive but permanently disconnected until someone restarted the service.

It also only ever announced `connected`, once, and never anything else. That
matters more than it looks: core only runs its reconnect catch-up after it has
seen a non-`connected` state followed by a `connected` one. An adapter that
never admits to being offline can reconnect all it likes and still not get the
missed messages back.
"""

DEFAULT_INITIAL_BACKOFF = 5
DEFAULT_MAX_BACKOFF = 300


async def run_connection_supervisor(
    create_client,
    notify,
    sleep,
    initial_backoff=DEFAULT_INITIAL_BACKOFF,
    max_backoff=DEFAULT_MAX_BACKOFF,
):
    """Connect, retrying network failures forever; return the client, or None.

    The client is built exactly once, outside the loop: telethon's session is a
    SQLite file, and rebuilding a client for the same session on every attempt
    walks straight into a file lock.

    Two failure kinds, same split as the LINE side. A connection failure is the
    network, so it is retried with a growing backoff and no attempt limit. Not
    being authorized is a credential problem — retrying that would never work
    and only risks the account, so it reports and returns None.
    """
    client = create_client()
    attempt = 0

    while True:
        attempt += 1
        try:
            await client.connect()
            if not await client.is_user_authorized():
                notify("error", {
                    "severity": "fatal",
                    "message": "Not authorized. Run 'python main.py --auth' first.",
                })
                return None
            notify("status", {"state": "connected"})
            return client
        except (ConnectionError, OSError):
            delay = min(initial_backoff * 2 ** (attempt - 1), max_backoff)
            # Said at the moment of failure, not after recovery — this is what
            # lets core know there was an outage to catch up from.
            notify("status", {"state": "reconnecting"})
            await sleep(delay)
