"""Runtime context shared by a server session."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from eo_data_mcp.config import ServerConfig
from eo_data_mcp.errors import ToolError
from eo_data_mcp.limits import RateLimiter
from eo_data_mcp.stac import CatalogSource, open_catalog


@dataclass
class Context:
    config: ServerConfig
    catalog: CatalogSource | None
    limiter: RateLimiter

    def require_catalog(self) -> CatalogSource:
        if self.catalog is None:
            raise ToolError(
                "catalog_not_configured",
                "No catalogue is configured. Pass --catalog or --demo.",
            )
        return self.catalog

    def charge(self) -> None:
        """Count one catalogue read, or refuse it when the window is full."""
        allowed, retry_after = self.limiter.allow()
        if not allowed:
            raise ToolError(
                "rate_limited",
                "Catalogue read refused because the rate limit is full.",
                {"retry_after_s": round(retry_after, 3)},
            )


def build_context(
    config: ServerConfig,
    *,
    clock: Callable[[], float] | None = None,
) -> Context:
    """Open a local catalogue immediately. Remote catalogues connect on first read."""
    if clock is None:
        limiter = RateLimiter(max_calls=config.rate_limit_count, window_s=config.rate_limit_window_s)
    else:
        limiter = RateLimiter(
            max_calls=config.rate_limit_count,
            window_s=config.rate_limit_window_s,
            clock=clock,
        )
    catalog: CatalogSource | None = None
    if config.catalog is not None:
        catalog = open_catalog(config.catalog, timeout_s=config.timeout_s, max_bytes=config.max_bytes)
    return Context(config=config, catalog=catalog, limiter=limiter)
