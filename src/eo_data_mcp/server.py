"""Minimal MCP stdio server for the Earth observation tools."""

from __future__ import annotations

import contextlib
import json
import sys
import traceback
from typing import Any, TextIO

from eo_data_mcp import __version__
from eo_data_mcp.context import Context
from eo_data_mcp.framing import iter_messages
from eo_data_mcp.tools import invoke, tool_descriptors

PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18")
DEFAULT_PROTOCOL = "2025-06-18"
INSTRUCTIONS = (
    "Earth observation STAC tools. Search bounding boxes are longitude, latitude (CRS84). "
    "EPSG:4326 registry axis order is latitude, longitude; coordinates are not swapped. "
    "Search limits, window sizes and response bytes are capped. "
    "plan_asset_window reports a pixel window and does not download imagery."
)
_MISSING = object()
_ARGUMENT_ERRORS = {"unknown_tool", "invalid_arguments"}


def handle_message(message: Any, ctx: Context) -> dict[str, Any] | None:
    """Answer one JSON-RPC message. Notifications return None."""
    try:
        return _dispatch(message, ctx)
    except Exception:
        traceback.print_exc(file=sys.stderr)
        message_id = message.get("id") if isinstance(message, dict) else None
        return rpc_error(message_id, -32603, "Internal error")


def serve_stdio(ctx: Context, stdin: TextIO, stdout: TextIO) -> int:
    """Serve MCP until stdin closes. Logs go to stderr."""
    reconfigure = getattr(stdout, "reconfigure", None)
    if callable(reconfigure):
        with contextlib.suppress(OSError, ValueError):
            reconfigure(line_buffering=True)
    if ctx.config.verbose:
        print("eo-data-mcp ready", file=sys.stderr)
    try:
        for raw in iter_messages(stdin):
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                _write(stdout, rpc_error(None, -32700, "Parse error"))
                continue
            response = handle_message(message, ctx)
            if response is not None:
                _write(stdout, response)
    except (ValueError, EOFError) as exc:
        _write(stdout, rpc_error(None, -32700, "Parse error"))
        print(f"framing error: {exc}", file=sys.stderr)
        return 1
    return 0


def rpc_error(message_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": message_id, "error": {"code": code, "message": message}}


def _dispatch(message: Any, ctx: Context) -> dict[str, Any] | None:
    if not isinstance(message, dict):
        return rpc_error(None, -32600, "Request must be a JSON object")
    if message.get("jsonrpc") != "2.0":
        return rpc_error(message.get("id"), -32600, "jsonrpc must be 2.0")
    method = message.get("method")
    if not isinstance(method, str):
        return rpc_error(message.get("id"), -32600, "method must be a string")
    message_id = message.get("id", _MISSING)
    params = message.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        error_id = None if message_id is _MISSING else message_id
        return rpc_error(error_id, -32602, "params must be an object")
    if message_id is _MISSING or message_id is None:
        return None
    if method == "initialize":
        result: dict[str, Any] = _initialize(params)
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": tool_descriptors()}
    elif method == "tools/call":
        result = _tools_call(params, ctx)
    else:
        return rpc_error(message_id, -32601, f"Method not found: {method}")
    return {"jsonrpc": "2.0", "id": message_id, "result": result}


def _initialize(params: dict[str, Any]) -> dict[str, Any]:
    requested = params.get("protocolVersion")
    chosen = requested if isinstance(requested, str) and requested in PROTOCOL_VERSIONS else DEFAULT_PROTOCOL
    return {
        "protocolVersion": chosen,
        "capabilities": {"tools": {"listChanged": False}},
        "serverInfo": {"name": "eo-data-mcp", "version": __version__},
        "instructions": INSTRUCTIONS,
    }


def _tools_call(params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    name = params.get("name")
    if not isinstance(name, str) or not name:
        payload = {"ok": False, "error": {"code": "invalid_arguments", "message": "tools/call needs a tool name."}}
        return _tool_result(payload, is_error=True)
    arguments = params.get("arguments", {})
    payload = invoke(name, arguments, ctx)
    error = payload.get("error")
    code = error.get("code") if isinstance(error, dict) else None
    return _tool_result(payload, is_error=payload.get("ok") is False and code in _ARGUMENT_ERRORS)


def _tool_result(payload: dict[str, Any], *, is_error: bool) -> dict[str, Any]:
    return {
        "content": [
            {
                "type": "text",
                "text": json.dumps(payload, separators=(",", ":"), ensure_ascii=False),
            }
        ],
        "isError": is_error,
    }


def _write(stdout: TextIO, message: dict[str, Any]) -> None:
    stdout.write(json.dumps(message, separators=(",", ":"), ensure_ascii=False) + "\n")
    stdout.flush()
