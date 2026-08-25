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

import sys

DEFAULT_INITIAL_BACKOFF = 5
DEFAULT_MAX_BACKOFF = 300
# How often we ask telethon whether it is still up. `is_connected()` is cheap
# and local — it reads a flag, it does not talk to Telegram — so polling it
# costs nothing and never counts against the account.
DEFAULT_POLL_INTERVAL = 5


def _log(message):
    print(message, file=sys.stderr)


def is_credential_failure(exc):
    """True when reconnecting could never work, however long we wait.

    A revoked or invalidated session is not a network problem. Retrying one is
    both useless and the exact shape of account risk we refuse to take, so it
    stops and says so, the same way the first-login supervisor does.
    """
    for cls in type(exc).__mro__:
        name = cls.__name__
        if name.startswith("AuthKey") or name in (
            "SessionRevokedError",
            "SessionExpiredError",
            "UnauthorizedError",
        ):
            return True
    return False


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


async def run_connection_lifecycle(
    create_client,
    notify,
    sleep,
    on_connected,
    **liveness_options,
):
    """Connect, wire the client up, then watch it for the rest of the process.

    The whole life of the connection in one place: the first login is retried by
    the F77 supervisor, `on_connected` registers the event handlers, and from
    then on the liveness supervisor keeps it alive. It does not return while the
    connection is recoverable.
    """
    client = await run_connection_supervisor(
        create_client=create_client,
        notify=notify,
        sleep=sleep,
    )
    if client is None:
        return None

    try:
        await on_connected(client)
    except Exception as e:
        # The daemon has just been told `connected`. Letting that stand while
        # the adapter is in fact unusable is the same lie this file exists to
        # remove, so the state is corrected before we give up.
        notify("status", {"state": "reconnecting"})
        notify("error", {"severity": "fatal", "message": f"Setup after connecting failed: {e}"})
        return client

    await run_liveness_supervisor(
        client,
        notify=notify,
        sleep=sleep,
        **liveness_options,
    )
    return client


async def run_liveness_supervisor(
    client,
    notify,
    sleep,
    poll_interval=DEFAULT_POLL_INTERVAL,
    initial_backoff=DEFAULT_INITIAL_BACKOFF,
    max_backoff=DEFAULT_MAX_BACKOFF,
    log=_log,
):
    """Watch a connection that is already up, and bring it back when it dies.

    This is the half F77 left open. Its loop ended at the first successful
    connect, so when telethon exhausted its own retries hours later there was
    nobody in the room: the adapter stayed alive, stayed silent, and stayed
    `connected` as far as the daemon could tell.

    Detection is by polling `client.is_connected()`. That is deliberate and it
    is the only option: measured against telethon 1.44.0, that flag stays True
    for the whole of telethon's internal retrying and flips to False exactly
    once, when telethon gives up for good — and telethon offers no callback for
    giving up (`_auto_reconnect_callback` fires only on success, and the
    ConnectionError is set on request futures that may not exist). One flip, no
    flapping, so `reconnecting` is said once per outage rather than once per
    retry; the display F80 put on screen would be worthless as a permanent red.

    Returns only when the session itself is dead. Anything else keeps it alive:
    an unhandled exception escaping here would recreate the original bug in a
    new place — a silent process whose last word was a lie.
    """
    while True:
        await sleep(poll_interval)

        try:
            if client.is_connected():
                continue

            # Said at the moment it goes down, once. Core's catch-up needs to
            # see a non-`connected` state before a `connected` one, or the
            # messages missed during the outage are never fetched.
            notify("status", {"state": "reconnecting"})
            if not await _reconnect_with_backoff(
                client, notify, sleep, initial_backoff, max_backoff, log
            ):
                return
            notify("status", {"state": "connected"})
        except Exception as e:
            log(f"[telegram] liveness check failed ({type(e).__name__}: {e}); still watching")


async def _reconnect_with_backoff(
    client, notify, sleep, initial_backoff, max_backoff, log
):
    """Retry until the connection is back. False means the session is dead.

    The same client object throughout: telethon's session is a SQLite file, and
    a second client over the same session walks into a file lock. It is also
    what keeps the event handlers — they hang off the client, so a reconnect
    that replaced it would leave the adapter connected, cheerful, and deaf.
    """
    attempt = 0
    while not client.is_connected():
        attempt += 1
        delay = min(initial_backoff * 2 ** (attempt - 1), max_backoff)
        try:
            await client.connect()
        except Exception as e:
            if is_credential_failure(e):
                notify("error", {
                    "severity": "fatal",
                    "message": "Telegram rejected the saved session. "
                               "Run 'python main.py --auth' again.",
                })
                return False
            # One line per attempt, and it says which attempt and when the next
            # one is, so an outage that lasts a night is readable afterwards
            # instead of being the same sentence ten thousand times.
            log(f"[telegram] reconnect attempt {attempt} failed "
                f"({type(e).__name__}); next try in {delay}s")
            await sleep(delay)
            continue

        if not client.is_connected():
            log(f"[telegram] reconnect attempt {attempt} did not take; "
                f"next try in {delay}s")
            await sleep(delay)

    log(f"[telegram] reconnected after {attempt} attempt(s)")
    return True
