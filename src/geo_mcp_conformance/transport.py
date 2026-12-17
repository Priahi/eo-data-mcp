"""In-process and stdio transports for the conformance runner."""

from __future__ import annotations

import json
import os
import queue
import shlex
import subprocess
import threading
from typing import Any, Protocol

from eo_data_mcp.config import ServerConfig
from eo_data_mcp.context import build_context
from eo_data_mcp.server import handle_message


class ProtocolError(Exception):
    """The MCP session did not follow the expected exchange."""


class Transport(Protocol):
    def initialize(self) -> dict[str, Any]: ...

    def list_tools(self) -> set[str]: ...

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]: ...

    def close(self) -> None: ...


class InProcessTransport:
    """Drive eo-data-mcp through its JSON-RPC handler, without a subprocess."""

    def __init__(self, catalog: str) -> None:
        self._ctx = build_context(ServerConfig(catalog=catalog))
        self._ids = 0

    def initialize(self) -> dict[str, Any]:
        return self._request(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "geo-mcp-conformance", "version": "0.1.0"},
            },
        )

    def list_tools(self) -> set[str]:
        result = self._request("tools/list", {})
        return _tool_names(result)

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        result = self._request("tools/call", {"name": name, "arguments": arguments})
        return parse_tool_result(result)

    def close(self) -> None:
        return None

    def _request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self._ids += 1
        response = handle_message(
            {"jsonrpc": "2.0", "id": self._ids, "method": method, "params": params},
            self._ctx,
        )
        if response is None:
            raise ProtocolError(f"{method} produced no response")
        if "error" in response:
            raise ProtocolError(f"{method} failed: {response['error']}")
        result = response.get("result")
        if not isinstance(result, dict):
            raise ProtocolError(f"{method} result was not an object")
        return result


class StdioTransport:
    """Start an MCP server command and speak newline-delimited JSON-RPC."""

    def __init__(self, command: str, *, timeout_s: float = 30.0) -> None:
        self.timeout_s = timeout_s
        self.stderr_lines: list[str] = []
        env = dict(os.environ)
        env["PYTHONUNBUFFERED"] = "1"
        try:
            self._proc = subprocess.Popen(
                shlex.split(command),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
            )
        except OSError as exc:
            raise ProtocolError(f"could not start server: {exc}") from exc
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._reader = threading.Thread(target=_read_stdout, args=(self._proc.stdout, self._lines), daemon=True)
        self._reader.start()
        if self._proc.stderr is not None:
            self._stderr = threading.Thread(
                target=_read_stderr,
                args=(self._proc.stderr, self.stderr_lines),
                daemon=True,
            )
            self._stderr.start()
        self._ids = 0

    def initialize(self) -> dict[str, Any]:
        return self._request(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "geo-mcp-conformance", "version": "0.1.0"},
            },
        )

    def list_tools(self) -> set[str]:
        return _tool_names(self._request("tools/list", {}))

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        return parse_tool_result(self._request("tools/call", {"name": name, "arguments": arguments}))

    def close(self) -> None:
        if self._proc.stdin is not None:
            self._proc.stdin.close()
        try:
            self._proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            self._proc.wait(timeout=2)

    def _request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if self._proc.poll() is not None:
            raise ProtocolError(f"server exited {self._proc.returncode}: {self._stderr_tail()}")
        if self._proc.stdin is None:
            raise ProtocolError("server stdin is closed")
        self._ids += 1
        message = {"jsonrpc": "2.0", "id": self._ids, "method": method, "params": params}
        self._proc.stdin.write(json.dumps(message, separators=(",", ":")) + "\n")
        self._proc.stdin.flush()
        try:
            line = self._lines.get(timeout=self.timeout_s)
        except queue.Empty as exc:
            raise ProtocolError(f"timed out waiting for {method}: {self._stderr_tail()}") from exc
        if line is None:
            raise ProtocolError(f"server closed stdout during {method}: {self._stderr_tail()}")
        try:
            response = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ProtocolError(f"server sent non-JSON during {method}: {line[:200]}") from exc
        if not isinstance(response, dict):
            raise ProtocolError(f"{method} response was not an object")
        if "error" in response:
            raise ProtocolError(f"{method} failed: {response['error']}")
        result = response.get("result")
        if not isinstance(result, dict):
            raise ProtocolError(f"{method} result was not an object")
        return result

    def _stderr_tail(self) -> str:
        return "".join(self.stderr_lines)[-500:]


def parse_tool_result(result: dict[str, Any]) -> dict[str, Any]:
    """Read the conformance envelope from a tools/call result."""
    structured = result.get("structuredContent")
    if isinstance(structured, dict):
        return structured
    content = result.get("content")
    if not isinstance(content, list) or not content:
        raise ProtocolError("tools/call returned no content")
    first = content[0]
    if not isinstance(first, dict) or first.get("type") != "text" or not isinstance(first.get("text"), str):
        raise ProtocolError("tools/call content was not text")
    try:
        payload = json.loads(first["text"])
    except json.JSONDecodeError as exc:
        raise ProtocolError("tools/call text was not JSON") from exc
    if not isinstance(payload, dict):
        raise ProtocolError("tools/call JSON was not an object")
    return payload


def _tool_names(result: dict[str, Any]) -> set[str]:
    tools = result.get("tools")
    if not isinstance(tools, list):
        raise ProtocolError("tools/list did not return a tools array")
    names: set[str] = set()
    for tool in tools:
        if isinstance(tool, dict) and isinstance(tool.get("name"), str):
            names.add(tool["name"])
    return names


def _read_stdout(stdout: Any, sink: queue.Queue[str | None]) -> None:
    if stdout is None:
        sink.put(None)
        return
    for line in stdout:
        sink.put(line)
    sink.put(None)


def _read_stderr(stderr: Any, sink: list[str]) -> None:
    for line in stderr:
        sink.append(line)
