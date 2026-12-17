"""Server limits. Defaults are the safe operating point for an agent."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ServerConfig:
    catalog: str | None = None
    max_items: int = 20
    max_bytes: int = 32 * 1024 * 1024
    max_window_pixels: int = 4_000_000
    rate_limit_count: int = 60
    rate_limit_window_s: float = 60.0
    timeout_s: float = 30.0
    verbose: bool = False

    def limits(self) -> dict[str, int | float]:
        return {
            "max_items": self.max_items,
            "max_bytes": self.max_bytes,
            "max_window_pixels": self.max_window_pixels,
            "rate_limit_count": self.rate_limit_count,
            "rate_limit_window_s": self.rate_limit_window_s,
            "timeout_s": self.timeout_s,
        }
