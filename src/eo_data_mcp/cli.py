"""Command line for the Earth observation MCP server."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from typing import Literal

from eo_data_mcp import __version__
from eo_data_mcp.config import ServerConfig
from eo_data_mcp.context import build_context
from eo_data_mcp.errors import ToolError
from eo_data_mcp.fixtures import demo_catalog
from eo_data_mcp.server import serve_stdio
from eo_data_mcp.support import assert_never
from eo_data_mcp.tools import invoke, tool_descriptors


class ConfigError(Exception):
    """The process was started with an invalid configuration."""


CommandName = Literal["tools", "serve", "call"]


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    command = _command(args.command)
    if command == "tools":
        return _print_tools()
    if command == "serve":
        return _serve(args)
    if command == "call":
        return _call(args)
    assert_never(command)


def _command(value: object) -> CommandName:
    if value == "tools":
        return "tools"
    if value == "serve":
        return "serve"
    if value == "call":
        return "call"
    raise ConfigError(f"Unknown command {value!r}.")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="eo-data-mcp",
        description="Earth observation STAC tools over the Model Context Protocol.",
    )
    parser.add_argument("--version", action="version", version=f"eo-data-mcp {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="Run the MCP server on stdin and stdout.")
    _add_catalog(serve)
    _add_limits(serve)

    sub.add_parser("tools", help="Print the tool list as JSON.")

    call = sub.add_parser("call", help="Call one tool and print the JSON envelope.")
    call.add_argument("tool", help="Tool name.")
    call.add_argument("--json", required=True, dest="payload", help="JSON object of tool arguments.")
    _add_catalog(call)
    _add_limits(call)
    return parser


def _add_catalog(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--catalog", default=None, help="STAC API root URL or a local catalog.json directory.")
    parser.add_argument("--demo", action="store_true", help="Use the synthetic offline catalogue shipped with the package.")


def _add_limits(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--max-items", type=int, default=None, help="Maximum items returned by one search.")
    parser.add_argument("--max-bytes", type=int, default=None, help="Maximum STAC response or window size in bytes.")
    parser.add_argument("--max-window-pixels", type=int, default=None, help="Maximum pixel count of a planned window.")
    parser.add_argument("--rate-limit", type=int, default=None, help="Catalogue reads allowed per 60 seconds.")
    parser.add_argument("--timeout", type=float, default=None, help="HTTP timeout in seconds.")
    parser.add_argument("--verbose", action="store_true", help="Log a ready message to stderr.")


def _print_tools() -> int:
    json.dump(tool_descriptors(), sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


def _serve(args: argparse.Namespace) -> int:
    try:
        config = _config_from_args(args, require_catalog=True)
        context = build_context(config)
    except (ConfigError, ToolError) as exc:
        print(_error_text(exc), file=sys.stderr)
        return 2
    return serve_stdio(context, sys.stdin, sys.stdout)


def _call(args: argparse.Namespace) -> int:
    try:
        payload = json.loads(args.payload)
    except json.JSONDecodeError:
        print("arguments are not JSON", file=sys.stderr)
        return 2
    try:
        config = _config_from_args(args, require_catalog=False)
        context = build_context(config)
    except (ConfigError, ToolError) as exc:
        print(_error_text(exc), file=sys.stderr)
        return 2
    envelope = invoke(args.tool, payload, context)
    json.dump(envelope, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0 if envelope.get("ok") is True else 1


def _config_from_args(args: argparse.Namespace, *, require_catalog: bool) -> ServerConfig:
    if args.demo and args.catalog:
        raise ConfigError("Pass either --demo or --catalog.")
    if args.demo:
        try:
            catalog: str | None = str(demo_catalog())
        except FileNotFoundError as exc:
            raise ConfigError(str(exc)) from exc
    elif args.catalog:
        catalog = args.catalog
    else:
        catalog = os.environ.get("EO_DATA_MCP_CATALOG") or None
    if require_catalog and not catalog:
        raise ConfigError("serve needs --catalog, --demo, or EO_DATA_MCP_CATALOG.")
    return ServerConfig(
        catalog=catalog,
        max_items=_limit(args.max_items, "EO_DATA_MCP_MAX_ITEMS", 20, "--max-items"),
        max_bytes=_limit(args.max_bytes, "EO_DATA_MCP_MAX_BYTES", 32 * 1024 * 1024, "--max-bytes"),
        max_window_pixels=_limit(
            args.max_window_pixels,
            "EO_DATA_MCP_MAX_WINDOW_PIXELS",
            4_000_000,
            "--max-window-pixels",
        ),
        rate_limit_count=_limit(args.rate_limit, "EO_DATA_MCP_RATE_LIMIT", 60, "--rate-limit"),
        timeout_s=_timeout(args.timeout),
        verbose=bool(args.verbose),
    )


def _limit(flag: int | None, env_name: str, default: int, flag_name: str) -> int:
    if flag is not None:
        if flag < 1:
            raise ConfigError(f"{flag_name} must be >= 1.")
        return flag
    raw = os.environ.get(env_name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{env_name} must be an integer.") from exc
    if value < 1:
        raise ConfigError(f"{env_name} must be >= 1.")
    return value


def _timeout(flag: float | None) -> float:
    if flag is not None:
        if flag <= 0:
            raise ConfigError("--timeout must be positive.")
        return float(flag)
    raw = os.environ.get("EO_DATA_MCP_TIMEOUT")
    if raw is None or raw.strip() == "":
        return 30.0
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigError("EO_DATA_MCP_TIMEOUT must be a number.") from exc
    if value <= 0:
        raise ConfigError("EO_DATA_MCP_TIMEOUT must be positive.")
    return value


def _error_text(exc: Exception) -> str:
    if isinstance(exc, ToolError):
        return exc.message
    return str(exc)
