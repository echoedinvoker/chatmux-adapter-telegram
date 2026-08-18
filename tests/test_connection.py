import pytest
from connection import run_connection_supervisor


class FakeClient:
    def __init__(self, fail_times):
        self.fail_times = fail_times
        self.calls = 0
        self.authorized = True

    async def connect(self):
        self.calls += 1
        if self.calls <= self.fail_times:
            raise ConnectionError("Connection to Telegram failed 5 time(s)")

    async def is_user_authorized(self):
        return self.authorized


@pytest.mark.asyncio
async def test_retries_until_the_network_comes_back():
    client = FakeClient(fail_times=2)
    waits = []

    async def fake_sleep(seconds):
        waits.append(seconds)

    result = await run_connection_supervisor(
        create_client=lambda: client,
        notify=lambda method, params: None,
        sleep=fake_sleep,
        initial_backoff=5,
        max_backoff=300,
    )

    assert result is client
    assert client.calls == 3
    assert waits == [5, 10]


@pytest.mark.asyncio
async def test_says_it_is_reconnecting_before_it_says_it_is_connected():
    client = FakeClient(fail_times=2)
    states = []

    def notify(method, params):
        if method == "status":
            states.append(params["state"])

    async def fake_sleep(seconds):
        pass

    await run_connection_supervisor(
        create_client=lambda: client,
        notify=notify,
        sleep=fake_sleep,
        initial_backoff=5,
        max_backoff=300,
    )

    assert states == ["reconnecting", "reconnecting", "connected"]


@pytest.mark.asyncio
async def test_does_not_retry_when_the_session_is_not_authorized():
    client = FakeClient(fail_times=0)
    client.authorized = False
    states = []
    errors = []

    async def fake_sleep(seconds):
        pass

    result = await run_connection_supervisor(
        create_client=lambda: client,
        notify=lambda m, p: (states if m == "status" else errors).append(p),
        sleep=fake_sleep,
        initial_backoff=5,
        max_backoff=300,
    )

    assert result is None
    assert client.calls == 1
    assert not any(p.get("state") == "connected" for p in states)
    assert len(errors) == 1
