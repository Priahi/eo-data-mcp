"""STAC datetime intervals."""

from __future__ import annotations

from datetime import datetime, timezone

from eo_data_mcp.errors import ToolError


def parse_instant(value: str) -> datetime:
    """Parse an RFC 3339 timestamp. A trailing ``Z`` means UTC."""
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ToolError("invalid_datetime", f"Cannot parse datetime {value!r}.") from exc
    if parsed.tzinfo is None:
        raise ToolError("invalid_datetime", f"Datetime {value!r} needs a timezone.")
    return parsed.astimezone(timezone.utc)


def parse_interval(value: str) -> tuple[datetime | None, datetime | None]:
    """Parse a STAC ``datetime`` query. Bounds are inclusive; ``..`` is open."""
    text = value.strip()
    if not text:
        raise ToolError("invalid_datetime", "datetime must not be empty.")
    if text.count("/") > 1:
        raise ToolError("invalid_datetime", "datetime may contain at most one '/'.")
    if "/" not in text:
        instant = parse_instant(text)
        return instant, instant
    start_text, end_text = text.split("/", 1)
    start = None if start_text in {"", ".."} else parse_instant(start_text)
    end = None if end_text in {"", ".."} else parse_instant(end_text)
    if start is None and end is None:
        raise ToolError("invalid_datetime", "datetime interval needs at least one bound.")
    if start is not None and end is not None and start > end:
        raise ToolError("invalid_datetime", "datetime interval start is after its end.")
    return start, end


def ranges_overlap(
    left: tuple[datetime | None, datetime | None],
    right: tuple[datetime, datetime],
) -> bool:
    """Inclusive overlap. A missing bound is open."""
    start, end = left
    item_start, item_end = right
    if start is not None and item_end < start:
        return False
    if end is not None and item_start > end:
        return False
    return True
