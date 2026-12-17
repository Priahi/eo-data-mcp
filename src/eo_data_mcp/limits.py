"""In-process rate limit for catalogue reads."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass
class RateLimiter:
    """Allow at most ``max_calls`` hits inside a sliding window."""

    max_calls: int
    window_s: float
    clock: Callable[[], float] = time.monotonic
    _hits: list[float] = field(default_factory=list)

    def allow(self) -> tuple[bool, float]:
        """Record a hit, or refuse it.

        Returns ``(allowed, retry_after_s)``. A refusal does not consume a hit.
        ``retry_after_s`` is zero when the call is allowed.
        """
        if self.max_calls < 1:
            raise ValueError("max_calls must be >= 1")
        now = self.clock()
        cutoff = now - self.window_s
        self._hits = [hit for hit in self._hits if hit > cutoff]
        if len(self._hits) >= self.max_calls:
            retry_after = self.window_s - (now - self._hits[0])
            return False, max(0.0, retry_after)
        self._hits.append(now)
        return True, 0.0
