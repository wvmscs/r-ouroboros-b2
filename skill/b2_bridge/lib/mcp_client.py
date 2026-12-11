# SPDX-FileCopyrightText: 2026 William VITAL, FR (wvmscs)
# SPDX-License-Identifier: GPL-3.0-or-later
"""A small MCP client for `b2 mcp --allow-send`, over its standard input and output.

One JSON-RPC message per line. Several calls may wait at the same time (b2 mcp answers up
to 16 at once, in any order): each answer finds its call by its `id`. The bridge never
gives b2 more than `--allow-send`: never `--allow-admin` nor `--allow-panic`."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
from collections.abc import Sequence
from typing import Any

PROTOCOL_VERSION = "2025-06-18"
# The only option given to `b2 mcp`.
B2_MCP_ARGS: Sequence[str] = ("mcp", "--allow-send")
# Longest wait for one answer that is not a long read of events.
CALL_TIMEOUT_SEC = 60.0
# Longest line b2 mcp may write (a photo of 16 MiB in base64, with room to spare).
LINE_LIMIT = 32 * 1024 * 1024


class B2Error(Exception):
    """b2 mcp is gone, did not answer in time, or refused a call."""


class B2ToolError(B2Error):
    """b2 mcp answered the call with an error (`isError`)."""


class McpClient:
    """One running `b2 mcp` and its session."""

    def __init__(self, process: asyncio.subprocess.Process) -> None:
        self._process = process
        self._next_id = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._write_lock = asyncio.Lock()
        self._reader = asyncio.ensure_future(self._read_loop())

    @classmethod
    async def start(cls, command: str, home: str = "", extra_env: dict[str, str] | None = None) -> McpClient:
        """Starts `<command> mcp --allow-send` (with `B2_HOME` when `home` is given) and opens the session."""
        env = dict(os.environ)
        env.update(extra_env or {})
        if home:
            env["B2_HOME"] = home
        process = await asyncio.create_subprocess_exec(
            command,
            *B2_MCP_ARGS,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env=env,
            limit=LINE_LIMIT,
        )
        client = cls(process)
        try:
            await client.request(
                "initialize",
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "r-ouroboros-b2", "version": "0.1.0"},
                },
            )
            await client._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        except BaseException:
            await client.close()
            raise
        return client

    @property
    def alive(self) -> bool:
        return self._process.returncode is None and not self._reader.done()

    async def _send(self, message: dict[str, Any]) -> None:
        stdin = self._process.stdin
        if stdin is None or stdin.is_closing():
            raise B2Error("b2 mcp is not running")
        async with self._write_lock:
            stdin.write(json.dumps(message, separators=(",", ":")).encode() + b"\n")
            try:
                await stdin.drain()
            except (BrokenPipeError, ConnectionResetError) as exc:
                raise B2Error("b2 mcp is not running") from exc

    async def _read_loop(self) -> None:
        stdout = self._process.stdout
        try:
            while stdout is not None:
                line = await stdout.readline()
                if not line:
                    break
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(message, dict):
                    continue
                future = self._pending.pop(message.get("id"), None) if isinstance(message.get("id"), int) else None
                if future is not None and not future.done():
                    future.set_result(message)
        finally:
            for future in self._pending.values():
                if not future.done():
                    future.set_exception(B2Error("b2 mcp stopped"))
            self._pending.clear()

    async def request(self, method: str, params: dict[str, Any], timeout: float = CALL_TIMEOUT_SEC) -> dict[str, Any]:
        """One JSON-RPC request; its `result`."""
        if not self.alive:
            raise B2Error("b2 mcp is not running")
        self._next_id += 1
        request_id = self._next_id
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        try:
            await self._send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
            answer = await asyncio.wait_for(future, timeout)
        except asyncio.TimeoutError as exc:
            raise B2Error(f"{method}: no answer from b2 mcp in {timeout:.0f} s") from exc
        finally:
            self._pending.pop(request_id, None)
        if "error" in answer:
            error = answer.get("error") or {}
            raise B2Error(f"{method}: {error.get('message') if isinstance(error, dict) else error}")
        result = answer.get("result")
        return result if isinstance(result, dict) else {}

    async def call_whole(self, tool: str, arguments: dict[str, Any], timeout: float = CALL_TIMEOUT_SEC) -> dict[str, Any]:
        """Calls a tool; its whole MCP result, every content block included."""
        result = await self.request("tools/call", {"name": tool, "arguments": arguments}, timeout)
        if result.get("isError") is True:
            raise B2ToolError(f"{tool}: {text_of(result)}")
        return result

    async def call(self, tool: str, arguments: dict[str, Any], timeout: float = CALL_TIMEOUT_SEC) -> Any:
        """Calls a tool; its result (`structuredContent.result`, else the text)."""
        result = await self.call_whole(tool, arguments, timeout)
        structured = result.get("structuredContent")
        if isinstance(structured, dict) and "result" in structured:
            return structured["result"]
        return text_of(result)

    async def close(self) -> None:
        """Closes the session: b2 mcp ends when its input closes; it is killed after 5 s."""
        stdin = self._process.stdin
        if stdin is not None and not stdin.is_closing():
            with contextlib.suppress(Exception):
                stdin.close()
        try:
            await asyncio.wait_for(self._process.wait(), 5)
        except (asyncio.TimeoutError, ProcessLookupError):
            with contextlib.suppress(ProcessLookupError):
                self._process.kill()
            with contextlib.suppress(Exception):
                await self._process.wait()
        self._reader.cancel()
        with contextlib.suppress(BaseException):
            await self._reader

    def kill(self) -> None:
        """Stops b2 mcp at once, without waiting (unload, Panic)."""
        with contextlib.suppress(ProcessLookupError):
            if self._process.returncode is None:
                self._process.kill()


def text_of(result: dict[str, Any]) -> str:
    blocks: list[Any] = result.get("content") if isinstance(result.get("content"), list) else []
    return "\n".join(str(block.get("text") or "") for block in blocks if isinstance(block, dict) and block.get("type") == "text")


def image_of(result: dict[str, Any]) -> dict[str, str] | None:
    """The image block of a `b2_file` answer: `{"mime", "data"}`, or None. A block without a
    type is no image: its type is never guessed."""
    blocks = result.get("content") if isinstance(result.get("content"), list) else []
    for block in blocks:
        if not isinstance(block, dict) or block.get("type") != "image" or not block.get("data"):
            continue
        mime = str(block.get("mimeType") or "").strip()
        if mime:
            return {"mime": mime, "data": str(block["data"])}
    return None
