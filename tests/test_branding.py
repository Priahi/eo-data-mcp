"""The repository stays vendor-neutral and keeps the one allowed personal link."""

from __future__ import annotations

import re
from pathlib import Path

from geo_mcp_conformance.checks import checks_for_suite

ROOT = Path(__file__).resolve().parents[1]
# Fragments stay split so this file does not contain the names it rejects.
_NEEDLES = (
    "sp" "arc",
    "al" "pyne",
    "terra" "scope",
    "defense" "scope",
    "trace" "os",
    "geo " "news",
    "atlas t" + "1",
    "atlas t" + "2",
    "atlas t" + "3",
    "atlas t" + "4",
    "atlas t" + "5",
    "atlas t" + "6",
)
FORBIDDEN = re.compile("|".join(re.escape(needle) for needle in _NEEDLES), re.IGNORECASE)


def test_repository_has_no_forbidden_branding() -> None:
    offenders: list[str] = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in {".git", ".pytest_cache", "__pycache__", ".venv"} for part in path.parts):
            continue
        if path.suffix in {".png", ".pyc"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if FORBIDDEN.search(text):
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


def test_readme_points_at_the_allowed_site_and_names_core_checks() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "https://parsariahi.com" in readme
    assert "Apache-2.0" in readme or "Apache License" in readme
    for check in checks_for_suite("core"):
        assert check.id in readme
