"""Pytest plugin: ``--mcp-server`` runs the suite and exposes ``conformance_report``."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from geo_mcp_conformance.runner import run_command


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--mcp-server", action="store", default=None, help="Command that starts the MCP server under test.")
    parser.addoption(
        "--mcp-suite",
        action="store",
        default="core",
        choices=["core", "extended", "all"],
        help="Conformance suite to run.",
    )
    parser.addoption("--mcp-tool-map", action="store", default=None, help="JSON file mapping canonical tool names.")


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "conformance: geospatial MCP conformance check")


@pytest.fixture(scope="session")
def conformance_report(pytestconfig: pytest.Config):
    """Scorecard for ``--mcp-server``. Skips when the option is omitted."""
    server = pytestconfig.getoption("--mcp-server")
    if not server:
        pytest.skip("pass --mcp-server to run the geospatial conformance suite")
    suite = pytestconfig.getoption("--mcp-suite")
    tool_map_path = pytestconfig.getoption("--mcp-tool-map")
    tool_map: dict[str, str] = {}
    if tool_map_path:
        payload = json.loads(Path(tool_map_path).read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise pytest.UsageError("--mcp-tool-map must contain a JSON object")
        tool_map = {str(key): str(value) for key, value in payload.items()}
    return run_command(str(server), suite, tool_map)
