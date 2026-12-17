"""Run a conformance suite and build a scorecard."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from eo_data_mcp.fixtures import demo_catalog
from geo_mcp_conformance.checks import Check, SuiteName, checks_for_suite
from geo_mcp_conformance.scorecard import CheckOutcome, Scorecard
from geo_mcp_conformance.transport import (
    InProcessTransport,
    ProtocolError,
    StdioTransport,
    Transport,
)


def run_in_process(
    suite: SuiteName,
    catalog: str | None = None,
    tool_map: dict[str, str] | None = None,
) -> Scorecard:
    """Run the suite against eo-data-mcp in this process."""
    transport = InProcessTransport(catalog or str(demo_catalog()))
    try:
        return run_suite(transport, suite, tool_map or {})
    finally:
        transport.close()


def run_command(command: str, suite: SuiteName, tool_map: dict[str, str] | None = None) -> Scorecard:
    """Start ``command`` as an MCP server and run the suite."""
    transport = StdioTransport(command)
    try:
        return run_suite(transport, suite, tool_map or {})
    finally:
        transport.close()


def run_suite(transport: Transport, suite: SuiteName, tool_map: dict[str, str]) -> Scorecard:
    started = _now()
    try:
        initialized = transport.initialize()
        offered = transport.list_tools()
    except ProtocolError as exc:
        return Scorecard(
            server={"name": None, "version": None},
            suite=suite,
            started_at=started,
            finished_at=_now(),
            checks=[
                CheckOutcome(
                    id="session",
                    description="Start the MCP session and list tools.",
                    status="error",
                    detail=str(exc),
                    duration_ms=0.0,
                    tool="",
                )
            ],
        )
    server = _server_info(initialized)
    outcomes: list[CheckOutcome] = []
    for check in checks_for_suite(suite):
        outcomes.append(_run_check(transport, check, offered, tool_map))
    return Scorecard(
        server=server,
        suite=suite,
        started_at=started,
        finished_at=_now(),
        checks=outcomes,
    )


def _run_check(
    transport: Transport,
    check: Check,
    offered: set[str],
    tool_map: dict[str, str],
) -> CheckOutcome:
    mapped = tool_map.get(check.tool, check.tool)
    started = time.perf_counter()
    if mapped not in offered:
        return CheckOutcome(
            id=check.id,
            description=check.description,
            status="failed",
            detail=f"{mapped} is not offered by the server",
            duration_ms=_elapsed(started),
            tool=mapped,
        )
    try:
        payload = transport.call_tool(mapped, check.arguments)
    except ProtocolError as exc:
        return CheckOutcome(
            id=check.id,
            description=check.description,
            status="error",
            detail=str(exc),
            duration_ms=_elapsed(started),
            tool=mapped,
        )
    detail = check.evaluate(payload)
    return CheckOutcome(
        id=check.id,
        description=check.description,
        status="passed" if detail is None else "failed",
        detail="" if detail is None else detail,
        duration_ms=_elapsed(started),
        tool=mapped,
    )


def _server_info(initialized: dict[str, Any]) -> dict[str, str | None]:
    info = initialized.get("serverInfo")
    if not isinstance(info, dict):
        return {"name": None, "version": None}
    name = info.get("name")
    version = info.get("version")
    return {
        "name": name if isinstance(name, str) else None,
        "version": version if isinstance(version, str) else None,
    }


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _elapsed(started: float) -> float:
    return (time.perf_counter() - started) * 1000
