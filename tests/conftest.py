"""Shared fixtures."""

from __future__ import annotations

from pathlib import Path

import pytest

from eo_data_mcp.config import ServerConfig
from eo_data_mcp.context import Context, build_context
from eo_data_mcp.fixtures import demo_catalog


@pytest.fixture(scope="session")
def catalog_path() -> Path:
    return demo_catalog()


@pytest.fixture
def demo_ctx(catalog_path: Path) -> Context:
    return build_context(ServerConfig(catalog=str(catalog_path)))
