"""Liveness of an *established* Telegram connection (F79).

F77 supervised the first login. This file is about the hours after it: on
2026-08-24 17:14:45 telethon's own background reconnect gave up, raised
ConnectionError into a Future nobody awaited, and the adapter went on claiming
`connected` for 21 hours while 211 messages piled up unseen.

⚠️ 這個檔案的替身刻意模擬「線路通不通」這個狀態變數，不是「函式會不會回傳成功」。
F78 踩過的形狀是替身把復原做成「換一個新容器」，於是三條測試全綠而缺陷還在。
"""

from datetime import datetime, timezone

import pytest
from telethon.errors import AuthKeyUnregisteredError
from telethon.tl.types import User

from connection import run_connection_lifecycle
from events import register_event_handlers


class LoopDone(Exception):
    """Ends a supervisor that is designed never to return on its own."""


class Wire:
    """The one state variable everything else is derived from."""

    def __init__(self, up=True):
        self.up = up

    def cut(self):
        self.up = False

    def restore(self):
        self.up = True


class FakeTelethonClient:
    """Shaped after telethon 1.44.0 as measured, not as convenient.

    Probe readings (2026-08-25, local proxy in front of a Telegram DC):
    after the wire is cut, `is_connected()` keeps returning True while telethon
    retries internally (35.1s), then flips to False exactly once, and stays
    False forever — 30s of restored network did not bring it back. Only an
    explicit `connect()` does.
    """

    def __init__(self, wire, polls_before_giving_up=3):
        self.wire = wire
        self.connect_calls = 0
        self.handlers = []
        self._user_connected = False
        self._polls_while_cut = 0
        self._polls_before_giving_up = polls_before_giving_up

    def is_connected(self):
        if self._user_connected and not self.wire.up:
            self._polls_while_cut += 1
            if self._polls_while_cut > self._polls_before_giving_up:
                self._user_connected = False
        return self._user_connected

    async def connect(self):
        self.connect_calls += 1
        await self._do_connect()

    async def _do_connect(self):
        """What one attempt does. Subclasses vary this without touching the count."""
        if not self.wire.up:
            raise ConnectionError("Connection to Telegram failed 5 time(s)")
        self._polls_while_cut = 0
        self._user_connected = True

    async def is_user_authorized(self):
        return True

    # --- the update-delivery path, mirroring telethon's own dispatch ---

    def on(self, event_builder):
        def deco(fn):
            self.handlers.append(fn)
            return fn

        return deco

    def list_event_handlers(self):
        return list(self.handlers)

    async def deliver(self, name_fragment, event):
        """Hand an update to the registered handler, the way telethon would."""
        for fn in self.handlers:
            if name_fragment in fn.__name__:
                return await fn(event)
        raise AssertionError(f"no handler matching {name_fragment} is registered")


class Clock:
    """Injected time. `at` schedules wire changes on a given sleep tick."""

    def __init__(self, stop_after=40, at=None):
        self.waits = []
        self.stop_after = stop_after
        self.at = at or {}

    async def sleep(self, seconds):
        self.waits.append(seconds)
        action = self.at.get(len(self.waits))
        if action:
            action()
        if len(self.waits) >= self.stop_after:
            raise LoopDone()


def collector():
    states = []
    errors = []

    def notify(method, params):
        if method == "status":
            states.append(params["state"])
        elif method == "error":
            errors.append(params)

    return notify, states, errors


async def _noop_on_connected(client):
    return None


# --------------------------------------------------------------------------
# Phase 0.3 — pin today's behaviour. Green here means the bug is present.
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_collector_can_see_a_reconnecting_state_at_all():
    """Proves the selector below is not testing a state that never exists.

    A negative assertion whose selector cannot match anything is green forever
    and means nothing, so the same collector is shown catching `reconnecting`
    on the startup path, where F77 does emit one.
    """
    wire = Wire(up=False)
    client = FakeTelethonClient(wire)
    notify, states, _ = collector()
    clock = Clock(stop_after=10, at={2: wire.restore})

    with pytest.raises(LoopDone):
        await run_connection_lifecycle(
            create_client=lambda: client,
            notify=notify,
            sleep=clock.sleep,
            on_connected=_noop_on_connected,
        )

    assert "reconnecting" in states


@pytest.mark.asyncio
async def test_losing_an_established_connection_is_announced():
    """The 2026-08-24 incident in one assertion.

    Today this fails: the lifecycle returns the moment the first connect
    succeeds, so when the wire dies afterwards there is nobody left to notice,
    and `connected` stands as the adapter's last word forever. Core only runs
    its reconnect catch-up after seeing a non-`connected` state, so that silence
    is exactly why 211 messages waited 21 hours for a manual restart.
    """
    wire = Wire()
    client = FakeTelethonClient(wire)
    notify, states, _ = collector()
    clock = Clock(stop_after=12, at={1: wire.cut})

    with pytest.raises(LoopDone):
        await run_connection_lifecycle(
            create_client=lambda: client,
            notify=notify,
            sleep=clock.sleep,
            on_connected=_noop_on_connected,
        )

    assert states[0] == "connected"
    assert "reconnecting" in states[1:]


@pytest.mark.asyncio
async def test_it_keeps_retrying_with_a_growing_backoff_and_says_when_it_is_back():
    """The outage ends without anyone restarting anything.

    ⚠️ 「重啟之後正常」不是本專案的證據——那是修之前就有的行為。這條釘的是
    **不重啟也會自己回來**，而且回來時說得出口，補抓才有觸發器。
    """
    wire = Wire()
    client = FakeTelethonClient(wire)
    notify, states, _ = collector()
    clock = Clock(stop_after=20, at={1: wire.cut, 12: wire.restore})

    with pytest.raises(LoopDone):
        await run_connection_lifecycle(
            create_client=lambda: client,
            notify=notify,
            sleep=clock.sleep,
            on_connected=_noop_on_connected,
        )

    assert states == ["connected", "reconnecting", "connected"]

    # Four polls to notice, then the retries. The ceiling has to be reached and
    # held, or a wrong exponent in the cap would ship green.
    backoffs = clock.waits[4:12]
    assert backoffs == [5, 10, 20, 40, 80, 160, 300, 300]
    assert max(backoffs) == 300


@pytest.mark.asyncio
async def test_it_reconnects_the_same_client_rather_than_building_a_new_one():
    """R4's false green, head on.

    A reconnect that swapped in a fresh client would look perfect from the
    outside — `connected` on the wire, every status in order — and would have
    thrown away every event handler on the way, leaving an adapter that is
    connected and deaf. That is strictly worse than today's failure, because
    today at least nothing claims to be working.
    """
    wire = Wire()
    client = FakeTelethonClient(wire)
    notify, states, _ = collector()
    clock = Clock(stop_after=14, at={1: wire.cut, 6: wire.restore})

    seen = []

    async def on_connected(c):
        seen.append(c)

    with pytest.raises(LoopDone):
        await run_connection_lifecycle(
            create_client=lambda: client,
            notify=notify,
            sleep=clock.sleep,
            on_connected=on_connected,
        )

    assert states == ["connected", "reconnecting", "connected"]
    assert seen == [client]
    assert client.connect_calls > 1


class SpyResponder:
    def __init__(self):
        self.notifications = []

    def notify(self, method, params):
        self.notifications.append((method, params))


class SpyIndex:
    def __init__(self):
        self.puts = []

    def put(self, message_id, chat_id):
        self.puts.append((message_id, chat_id))

    def get(self, message_id):
        return None


class FakeMsg:
    photo = video = sticker = document = file = None
    id = 4242
    chat_id = 8546705305
    sender_id = 7869659098
    text = "後來還是等到了"

    def __init__(self):
        self.date = datetime(2026, 8, 25, tzinfo=timezone.utc)

    async def get_sender(self):
        class Sender:
            first_name = "Matt"
            last_name = None

        return Sender()


def _new_message_event(msg):
    class Ev:
        message = msg

        async def get_chat(self):
            return User(id=1, first_name="Matt")

    return Ev()


@pytest.mark.asyncio
async def test_a_message_arriving_after_the_outage_still_reaches_the_daemon():
    """What the user actually cares about: the messages come back.

    Counting handlers would prove nothing — they live on the client, so the
    count survives whatever the reconnect does. This drives the real
    `register_event_handlers` and then pushes an update through the same
    dispatch telethon uses, after the outage, and checks it comes out the other
    end as an event on the wire.
    """
    wire = Wire()
    client = FakeTelethonClient(wire)
    responder = SpyResponder()
    index = SpyIndex()
    notify, states, _ = collector()
    clock = Clock(stop_after=14, at={1: wire.cut, 6: wire.restore})

    async def on_connected(c):
        register_event_handlers(c, responder, index)

    with pytest.raises(LoopDone):
        await run_connection_lifecycle(
            create_client=lambda: client,
            notify=notify,
            sleep=clock.sleep,
            on_connected=on_connected,
        )

    assert states == ["connected", "reconnecting", "connected"]

    await client.deliver("new_message", _new_message_event(FakeMsg()))

    events = [p for m, p in responder.notifications if m == "event"]
    assert len(events) == 1
    assert events[0]["content"] == {"type": "text", "text": "後來還是等到了"}
    assert events[0]["platform_message_id"] == "4242"


class ExplodingClient(FakeTelethonClient):
    """Raises something nobody planned for, the first time it is asked to reconnect."""

    def __init__(self, wire, exc):
        super().__init__(wire)
        self.exc = exc
        self.raised = False

    async def _do_connect(self):
        if not self.raised and self.connect_calls > 1:
            self.raised = True
            raise self.exc
        await FakeTelethonClient._do_connect(self)


@pytest.mark.asyncio
async def test_an_unexpected_error_does_not_leave_the_watcher_dead_and_silent():
    """The original bug, one level up.

    telethon can raise things that are neither ConnectionError nor OSError — a
    locked session file, a botched DC migration. If one of those escaped the
    watcher, the task would die with `reconnecting` as its final word and
    nothing left polling: the same silent, lying process, just in a new place.
    """
    wire = Wire()
    client = ExplodingClient(wire, ValueError("something telethon never documented"))
    notify, states, errors = collector()
    clock = Clock(stop_after=16, at={1: wire.cut, 6: wire.restore})

    with pytest.raises(LoopDone):
        await run_connection_lifecycle(
            create_client=lambda: client,
            notify=notify,
            sleep=clock.sleep,
            on_connected=_noop_on_connected,
        )

    assert client.raised
    # It recovered anyway, and it is still watching (LoopDone means the poll
    # loop was still asking for sleeps at the end).
    assert states == ["connected", "reconnecting", "connected"]
    assert errors == []


class RevokedSessionClient(FakeTelethonClient):
    async def _do_connect(self):
        if self.connect_calls == 1:
            return await FakeTelethonClient._do_connect(self)
        raise AuthKeyUnregisteredError(request=None)


@pytest.mark.asyncio
async def test_a_revoked_session_stops_instead_of_hammering_the_account():
    """Account safety outranks automatic recovery.

    A session Telegram has rejected will not come back by being asked again,
    and asking forever is exactly the behaviour that gets an account flagged.
    It says so, in the same shape the first-login supervisor uses, and stops.
    """
    wire = Wire()
    client = RevokedSessionClient(wire)
    notify, states, errors = collector()
    clock = Clock(stop_after=30, at={1: wire.cut})

    await run_connection_lifecycle(
        create_client=lambda: client,
        notify=notify,
        sleep=clock.sleep,
        on_connected=_noop_on_connected,
    )

    assert states == ["connected", "reconnecting"]
    assert len(errors) == 1
    assert errors[0]["severity"] == "fatal"
    # Two: the first login, and one rejected retry. Not a loop.
    assert client.connect_calls == 2


@pytest.mark.asyncio
async def test_failing_to_wire_up_after_connecting_withdraws_the_connected_claim():
    """`connected` must never be the last word from a process that cannot work.

    If registering the handlers blows up — a bad data dir, a disk error — the
    connection is technically up and functionally useless. Leaving the daemon
    believing it is fine is the exact failure this project exists to end.
    """
    wire = Wire()
    client = FakeTelethonClient(wire)
    notify, states, errors = collector()
    clock = Clock(stop_after=30)

    async def on_connected(c):
        raise OSError("data dir is not writable")

    await run_connection_lifecycle(
        create_client=lambda: client,
        notify=notify,
        sleep=clock.sleep,
        on_connected=on_connected,
    )

    assert states == ["connected", "reconnecting"]
    assert errors and errors[0]["severity"] == "fatal"


@pytest.mark.asyncio
async def test_states_always_alternate_across_repeated_outages():
    """The invariant core depends on, over a whole process lifetime.

    Two `connected` in a row and the second outage's messages are never fetched;
    a `reconnecting` per retry and F80's warning becomes permanent furniture
    the user learns to ignore.
    """
    wire = Wire()
    client = FakeTelethonClient(wire)
    notify, states, _ = collector()
    clock = Clock(
        stop_after=40,
        at={1: wire.cut, 6: wire.restore, 11: wire.cut, 18: wire.restore},
    )

    with pytest.raises(LoopDone):
        await run_connection_lifecycle(
            create_client=lambda: client,
            notify=notify,
            sleep=clock.sleep,
            on_connected=_noop_on_connected,
        )

    assert states == ["connected", "reconnecting", "connected", "reconnecting", "connected"]
    for earlier, later in zip(states, states[1:]):
        assert earlier != later


class ClientThatBreaksWhenAsked(FakeTelethonClient):
    """The health check itself blows up — telethon internals, once."""

    def __init__(self, wire):
        super().__init__(wire)
        self.broke = False

    def is_connected(self):
        if self._user_connected and not self.broke:
            self.broke = True
            raise RuntimeError("telethon internals in a state nobody planned for")
        return FakeTelethonClient.is_connected(self)


@pytest.mark.asyncio
async def test_a_broken_health_check_does_not_end_the_watch():
    """The poll is the only thing standing between an outage and 21 hours of silence.

    If asking "are you still there?" can itself throw and take the watcher with
    it, the adapter is back to having nobody in the room — and this time with a
    process that looks perfectly healthy from outside.
    """
    wire = Wire()
    client = ClientThatBreaksWhenAsked(wire)
    notify, states, _ = collector()
    clock = Clock(stop_after=16, at={2: wire.cut, 8: wire.restore})

    with pytest.raises(LoopDone):
        await run_connection_lifecycle(
            create_client=lambda: client,
            notify=notify,
            sleep=clock.sleep,
            on_connected=_noop_on_connected,
        )

    assert client.broke
    # It survived the broken check and still did its job on the outage after it.
    assert states == ["connected", "reconnecting", "connected"]
