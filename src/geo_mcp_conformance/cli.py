"""geo-mcp-conformance command line."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from eo_data_mcp.support import assert_never
from geo_mcp_conformance import __version__
from geo_mcp_conformance.checks import SuiteName, checks_for_suite
from geo_mcp_conformance.runner import run_command, run_in_process
from geo_mcp_conformance.scorecard import ReportFormat, render

CommandName = Literal["run", "list-checks"]


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    command: CommandName
    if args.command == "run":
        command = "run"
    elif args.command == "list-checks":
        command = "list-checks"
    else:
        print("a command is required", file=sys.stderr)
        return 2
    if command == "run":
        return _run(args)
    if command == "list-checks":
        return _list_checks(args)
    assert_never(command)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="geo-mcp-conformance",
        description="Run geospatial conformance checks against an MCP server.",
    )
    parser.add_argument("--version", action="version", version=f"geo-mcp-conformance {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="Run a suite and print a scorecard.")
    run.add_argument("--server", default=None, help='MCP server command, for example "eo-data-mcp serve --demo".')
    run.add_argument("--in-process", action="store_true", help="Run the reference server inside this process.")
    run.add_argument("--catalog", default=None, help="Catalogue for --in-process. Defaults to the demo fixture.")
    run.add_argument("--suite", default="core", choices=["core", "extended", "all"])
    run.add_argument("--format", default="markdown", choices=["markdown", "json"], dest="report_format")
    run.add_argument("--output", default=None, help="Also write the scorecard to this path.")
    run.add_argument("--tool-map", default=None, help="JSON object mapping canonical tool names to server tool names.")

    listed = sub.add_parser("list-checks", help="Print the checks in a suite as JSON.")
    listed.add_argument("--suite", default="all", choices=["core", "extended", "all"])
    return parser


def _run(args: argparse.Namespace) -> int:
    if args.in_process and args.server:
        print("Pass either --in-process or --server.", file=sys.stderr)
        return 2
    if not args.in_process and not args.server:
        print("Pass --in-process or --server.", file=sys.stderr)
        return 2
    try:
        tool_map = _load_tool_map(args.tool_map)
        suite: SuiteName = args.suite
        if args.in_process:
            scorecard = run_in_process(suite, args.catalog, tool_map)
        else:
            scorecard = run_command(args.server, suite, tool_map)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    report_format: ReportFormat = args.report_format
    text = render(scorecard, report_format)
    sys.stdout.write(text)
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
    return 0 if scorecard.ok else 1


def _list_checks(args: argparse.Namespace) -> int:
    suite: SuiteName = args.suite
    payload = [
        {
            "id": check.id,
            "suite": check.suite,
            "tool": check.tool,
            "description": check.description,
        }
        for check in checks_for_suite(suite)
    ]
    json.dump(payload, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


def _load_tool_map(path: str | None) -> dict[str, str]:
    if path is None:
        return {}
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("--tool-map must be a JSON object")
    mapped: dict[str, str] = {}
    for key, value in payload.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise ValueError("--tool-map values must be strings")
        mapped[key] = value
    return mapped
