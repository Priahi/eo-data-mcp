"""JSON and Markdown scorecards."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal

from geo_mcp_conformance.support import assert_never

Status = Literal["passed", "failed", "error", "skipped"]
ReportFormat = Literal["json", "markdown"]


@dataclass
class CheckOutcome:
    id: str
    description: str
    status: Status
    detail: str
    duration_ms: float
    tool: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "description": self.description,
            "status": self.status,
            "detail": self.detail,
            "duration_ms": round(self.duration_ms, 3),
            "tool": self.tool,
        }


@dataclass
class Scorecard:
    server: dict[str, str | None]
    suite: str
    started_at: str
    finished_at: str
    checks: list[CheckOutcome]

    @property
    def summary(self) -> dict[str, int]:
        counts = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0}
        for check in self.checks:
            status = check.status
            if status == "passed":
                counts["passed"] += 1
            elif status == "failed":
                counts["failed"] += 1
            elif status == "error":
                counts["errors"] += 1
            elif status == "skipped":
                counts["skipped"] += 1
            else:
                assert_never(status)
        counts["total"] = len(self.checks)
        return counts

    @property
    def ok(self) -> bool:
        summary = self.summary
        return summary["failed"] == 0 and summary["errors"] == 0 and summary["total"] > 0

    def as_dict(self) -> dict[str, Any]:
        summary = self.summary
        return {
            "server": self.server,
            "suite": self.suite,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "summary": summary,
            "ok": self.ok,
            "checks": [check.as_dict() for check in self.checks],
        }


def render(scorecard: Scorecard, report_format: ReportFormat) -> str:
    if report_format == "json":
        return json.dumps(scorecard.as_dict(), indent=2) + "\n"
    if report_format == "markdown":
        return _markdown(scorecard)
    assert_never(report_format)


def _markdown(scorecard: Scorecard) -> str:
    summary = scorecard.summary
    server_name = scorecard.server.get("name") or "unknown"
    server_version = scorecard.server.get("version") or ""
    title = f"{server_name} {server_version}".strip()
    lines = [
        "# Geospatial MCP conformance",
        "",
        f"- Server: {title}",
        f"- Suite: {scorecard.suite}",
        f"- Started: {scorecard.started_at}",
        f"- Finished: {scorecard.finished_at}",
        (
            f"- Result: {summary['passed']} passed, {summary['failed']} failed, "
            f"{summary['errors']} errors, {summary['skipped']} skipped"
        ),
        "",
        "| Check | Status | Detail |",
        "|---|---|---|",
    ]
    for check in scorecard.checks:
        lines.append(f"| {_cell(check.id)} | {check.status} | {_cell(check.detail)} |")
    lines.append("")
    return "\n".join(lines)


def _cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")
