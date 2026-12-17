"""Path to the synthetic STAC catalogue shipped with the package."""

from __future__ import annotations

from pathlib import Path


def demo_catalog() -> Path:
    """Return the offline demo catalogue directory.

    The catalogue is synthetic. It is for tests, the conformance suite, and
    local MCP clients. It is not a copy of an operational archive.
    """
    path = Path(__file__).resolve().parent / "fixtures" / "stac"
    catalog = path / "catalog.json"
    if not catalog.is_file():
        raise FileNotFoundError(f"demo catalogue is missing at {catalog}")
    return path
