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
    "at" "las t" + "1",
    "at" "las t" + "2",
    "at" "las t" + "3",
    "at" "las t" + "4",
    "at" "las t" + "5",
    "at" "las t" + "6",
    "at" "las",
    "cas" "cade",
    "vi" "per",
    "pla" "net",
    "sky" "watch",
    "0009-0002-8005-" "967X",
)
FORBIDDEN = re.compile("|".join(re.escape(needle) for needle in _NEEDLES), re.IGNORECASE)


def test_repository_has_no_forbidden_branding() -> None:
    offenders: list[str] = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in {".git", ".pytest_cache", "__pycache__", ".venv", ".mypy_cache", ".ruff_cache", "dist", "build"} for part in path.parts):
            continue
        if path.name.endswith(".egg-info") or any(part.endswith(".egg-info") for part in path.parts):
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
    assert "https://github.com/Priahi/eo-data-mcp" in readme
    assert "pip install eo-data-mcp" in readme
    assert "Claude Desktop" in readme
    assert "Cursor" in readme
    assert "@modelcontextprotocol/inspector" in readme
    assert "earth-search.aws.element84.com" in readme
    assert "sentinel-2-l2a" in readme
    assert "Toronto" in readme
    assert "Apache-2.0" in readme or "Apache License" in readme
    for check in checks_for_suite("core"):
        assert check.id in readme


def test_docs_have_no_em_dash() -> None:
    em_dash = chr(0x2014)
    offenders: list[str] = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or path.suffix not in {".md", ".py", ".toml", ".yml", ".yaml", ".txt"}:
            continue
        if any(part in {".git", ".pytest_cache", "__pycache__", ".venv", "dist", "build"} for part in path.parts):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if em_dash in text:
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


def test_release_metadata_and_workflows() -> None:
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'name = "Parsa Riahi"' in project
    assert 'requires-python = ">=3.11"' in project
    assert "Apache-2.0" in project
    assert "Programming Language :: Python :: 3.13" in project
    assert "https://github.com/Priahi/eo-data-mcp" in project
    assert 'eo-data-mcp = "eo_data_mcp.cli:main"' in project
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "0.1.0" in changelog
    assert (ROOT / "SECURITY.md").is_file()
    publish = (ROOT / ".github/workflows/publish.yml").read_text(encoding="utf-8")
    assert "pypa/gh-action-pypi-publish@release/v1" in publish
    assert "id-token: write" in publish
    assert "environment: pypi" in publish
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    for version in ("3.11", "3.12", "3.13"):
        assert version in ci
    for command in ("ruff check", "mypy", "pytest", "python -m build", "twine check"):
        assert command in ci
