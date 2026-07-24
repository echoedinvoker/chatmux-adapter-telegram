import asyncio
import json
import pytest
import pytest_asyncio
from responder import Responder


def make_streams():
    """Create mock stdin (asyncio.StreamReader) + capture write function."""
    reader = asyncio.StreamReader()
    captured = bytearray()

    def write_fn(data: str) -> None:
        captured.extend(data.encode())

    return reader, write_fn, captured


def feed_request(reader, method, req_id, params=None):
    msg = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
    reader.feed_data((json.dumps(msg) + "\n").encode())


def parse_responses(captured_data):
    lines = captured_data.decode().strip().split("\n")
    return [json.loads(line) for line in lines if line.strip()]


@pytest.mark.asyncio
async def test_handler_called_and_response_sent():
    reader, write_fn, captured = make_streams()

    responder = Responder(reader, write_fn)
    handler_called = asyncio.Event()
    received_params = {}

    async def handle_init(params):
        received_params.update(params)
        handler_called.set()
        return {"platform": "telegram", "can_send": True}

    responder.on_request("initialize", handle_init)

    task = asyncio.create_task(responder.run())
    feed_request(reader, "initialize", 1, {"data_dir": "/tmp", "platform": "telegram"})

    await asyncio.wait_for(handler_called.wait(), timeout=1.0)
    await asyncio.sleep(0.05)

    reader.feed_eof()
    await asyncio.wait_for(task, timeout=1.0)

    assert received_params == {"data_dir": "/tmp", "platform": "telegram"}

    responses = parse_responses(captured)
    assert len(responses) == 1
    assert responses[0]["jsonrpc"] == "2.0"
    assert responses[0]["id"] == 1
    assert responses[0]["result"] == {"platform": "telegram", "can_send": True}


@pytest.mark.asyncio
async def test_notification_sent():
    reader, write_fn, captured = make_streams()

    responder = Responder(reader, write_fn)

    responder.notify("event", {"type": "message", "text": "hello"})
    await asyncio.sleep(0.05)

    responses = parse_responses(captured)
    assert len(responses) == 1
    assert responses[0]["jsonrpc"] == "2.0"
    assert "id" not in responses[0]
    assert responses[0]["method"] == "event"
    assert responses[0]["params"]["type"] == "message"


@pytest.mark.asyncio
async def test_unknown_method_returns_error():
    reader, write_fn, captured = make_streams()

    responder = Responder(reader, write_fn)

    task = asyncio.create_task(responder.run())
    feed_request(reader, "nonexistent", 42)

    await asyncio.sleep(0.1)
    reader.feed_eof()
    await asyncio.wait_for(task, timeout=1.0)

    responses = parse_responses(captured)
    assert len(responses) == 1
    assert responses[0]["id"] == 42
    assert responses[0]["error"]["code"] == -32601
    assert "not found" in responses[0]["error"]["message"].lower()


@pytest.mark.asyncio
async def test_handler_exception_returns_error():
    reader, write_fn, captured = make_streams()

    responder = Responder(reader, write_fn)

    async def bad_handler(params):
        raise ValueError("something broke")

    responder.on_request("fail", bad_handler)

    task = asyncio.create_task(responder.run())
    feed_request(reader, "fail", 7)

    await asyncio.sleep(0.1)
    reader.feed_eof()
    await asyncio.wait_for(task, timeout=1.0)

    responses = parse_responses(captured)
    assert len(responses) == 1
    assert responses[0]["id"] == 7
    assert responses[0]["error"]["code"] == -32000
    assert "something broke" in responses[0]["error"]["message"]
