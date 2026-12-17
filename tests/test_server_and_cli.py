"""MCP framing and the command line."""

from __future__ import annotations

import json
import subprocess
import sys
from io import StringIO
from pathlib import Path

import pytest

from eo_data_mcp.cli import main
from eo_data_mcp.config import ServerConfig
from eo_data_mcp.context import build_context
from eo_data_mcp.fixtures import demo_catalog
from eo_data_mcp.server import handle_message, serve_stdio


def _ctx():
    return build_context(ServerConfig(catalog=str(demo_catalog())))


def test_initialize_lists_tools_and_calls_one() -> None:
    ctx = _ctx()
    initialized = handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "clientInfo": {"name": "test", "version": "0"}},
        },
        ctx,
    )
    assert initialized is not None
    assert initialized["result"]["serverInfo"]["name"] == "eo-data-mcp"
    assert "longitude, latitude" in initialized["result"]["instructions"]
    listed = handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, ctx)
    assert listed is not None
    names = {tool["name"] for tool in listed["result"]["tools"]}
    assert "stac_search" in names
    assert "plan_asset_window" in names
    called = handle_message(
        {
            "jsonrpc": "2.0",
            "id": "crs",
            "method": "tools/call",
            "params": {"name": "validate_crs", "arguments": {"crs": "EPSG:4326"}},
        },
        ctx,
    )
    assert called is not None
    payload = json.loads(called["result"]["content"][0]["text"])
    assert payload["result"]["stac_axis_order"] == ["lon", "lat"]
    assert called["result"]["isError"] is False


def test_notifications_do_not_reply_and_unknown_methods_do() -> None:
    ctx = _ctx()
    assert handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}, ctx) is None
    missing = handle_message({"jsonrpc": "2.0", "id": 3, "method": "resources/list"}, ctx)
    assert missing is not None
    assert missing["error"]["code"] == -32601
    invalid = handle_message({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "nope"}}, ctx)
    assert invalid is not None
    assert invalid["result"]["isError"] is True


def test_stdio_ndjson_and_content_length() -> None:
    ctx = _ctx()
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    stdin = StringIO(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n" + json.dumps(ping) + "\n")
    stdout = StringIO()
    assert serve_stdio(ctx, stdin, stdout) == 0
    lines = [line for line in stdout.getvalue().splitlines() if line]
    assert len(lines) == 1
    assert json.loads(lines[0])["result"] == {}

    body = json.dumps({"jsonrpc": "2.0", "id": 7, "method": "ping"})
    framed = StringIO(f"Content-Length: {len(body)}\r\n\r\n{body}")
    framed_out = StringIO()
    assert serve_stdio(ctx, framed, framed_out) == 0
    response = json.loads(framed_out.getvalue().strip())
    assert response["id"] == 7
    assert "\n" not in framed_out.getvalue().strip()


def test_cli_tools_call_and_usage(capsys) -> None:
    assert main(["tools"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert any(tool["name"] == "describe_licence" for tool in listed)
    assert main(["call", "validate_crs", "--json", '{"crs": "EPSG:4326"}']) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert main(["call", "validate_crs", "--json", "not-json"]) == 2
    assert main(["serve"]) == 2
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0


def test_module_help_and_tools_smoke() -> None:
    help_run = subprocess.run(
        [sys.executable, "-m", "eo_data_mcp", "--help"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert help_run.returncode == 0
    assert "serve" in help_run.stdout
    tools_run = subprocess.run(
        [sys.executable, "-m", "eo_data_mcp", "tools"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert tools_run.returncode == 0
    assert "stac_search" in tools_run.stdout
    assert tools_run.stderr == ""
    call_run = subprocess.run(
        [sys.executable, "-m", "eo_data_mcp", "call", "validate_bbox", "--json", '{"bbox": [-10, -10, 10, 10], "crs": "CRS84"}'],
        check=False,
        capture_output=True,
        text=True,
    )
    assert call_run.returncode == 0
    assert json.loads(call_run.stdout)["result"]["valid"] is True
    assert Path(demo_catalog(), "catalog.json").is_file()
