"""Pytest plugin: ``--mcp-server`` runs the suite and exposes ``conformance_report``."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from geo_mcp_conformance.checks import SuiteName
from geo_mcp_conformance.runner import run_command
from geo_mcp_conformance.scorecard import Scorecard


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
def conformance_report(pytestconfig: pytest.Config) -> Scorecard:
    """Scorecard for ``--mcp-server``. Skips when the option is omitted."""
    server = pytestconfig.getoption("--mcp-server")
    if not isinstance(server, str) or not server:
        pytest.skip("pass --mcp-server to run the geospatial conformance suite")
    return run_command(
        server,
        _suite(pytestconfig.getoption("--mcp-suite")),
        _tool_map(pytestconfig.getoption("--mcp-tool-map")),
    )


def _suite(value: object) -> SuiteName:
    if value == "core":
        return "core"
    if value == "extended":
        return "extended"
    if value == "all":
        return "all"
    raise pytest.UsageError("--mcp-suite must be core, extended, or all")


def _tool_map(path: object) -> dict[str, str]:
    if path is None:
        return {}
    if not isinstance(path, str):
        raise pytest.UsageError("--mcp-tool-map must be a path")
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise pytest.UsageError("--mcp-tool-map must contain a JSON object")
    mapped: dict[str, str] = {}
    for key, value in payload.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise pytest.UsageError("--mcp-tool-map values must be strings")
        mapped[key] = value
    return mapped
