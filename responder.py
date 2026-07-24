"""JSON-RPC responder over stdin/stdout for chatmux adapter protocol."""

import asyncio
import json
import sys
from typing import Any, Callable, Awaitable, Protocol

sys.stdout.reconfigure(line_buffering=True)

Handler = Callable[[dict], Awaitable[Any]]


class WriteFn(Protocol):
    def __call__(self, data: str) -> None: ...


def stdout_write(data: str) -> None:
    sys.stdout.write(data)


class Responder:
    def __init__(self, reader: asyncio.StreamReader, write: WriteFn | Any = None):
        self._reader = reader
        if write is None:
            self._write = stdout_write
        elif hasattr(write, 'write') and callable(write.write):
            self._write_obj = write
            self._write = self._writer_adapter
        else:
            self._write = write
        self._handlers: dict[str, Handler] = {}

    def _writer_adapter(self, data: str) -> None:
        self._write_obj.write(data.encode())

    def on_request(self, method: str, handler: Handler) -> None:
        self._handlers[method] = handler

    def notify(self, method: str, params: Any) -> None:
        msg = {"jsonrpc": "2.0", "method": method, "params": params}
        self._write(json.dumps(msg, ensure_ascii=False) + "\n")

    async def run(self) -> None:
        while True:
            line = await self._reader.readline()
            if not line:
                break
            line = line.decode().strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue

            req_id = msg.get("id")
            method = msg.get("method", "")

            handler = self._handlers.get(method)
            if handler is None:
                self._send_error(req_id, -32601, f"Method not found: {method}")
                continue

            try:
                result = await handler(msg.get("params", {}))
                self._send_response(req_id, result)
            except Exception as e:
                self._send_error(req_id, -32000, str(e))

    def _send_response(self, req_id: int, result: Any) -> None:
        msg = {"jsonrpc": "2.0", "id": req_id, "result": result}
        self._write(json.dumps(msg, ensure_ascii=False) + "\n")

    def _send_error(self, req_id: int, code: int, message: str) -> None:
        msg = {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}
        self._write(json.dumps(msg, ensure_ascii=False) + "\n")
