"""Bounded HTTP GET for public STAC API documents."""

from __future__ import annotations

import json
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from eo_data_mcp.errors import ToolError

USER_AGENT = "eo-data-mcp/0.1.0 (+https://parsariahi.com)"


class HttpClient:
    """Read a JSON document, stopping once ``max_bytes`` is exceeded."""

    def __init__(self, *, timeout_s: float, max_bytes: int) -> None:
        if timeout_s <= 0:
            raise ValueError("timeout_s must be positive")
        if max_bytes < 1:
            raise ValueError("max_bytes must be positive")
        self.timeout_s = timeout_s
        self.max_bytes = max_bytes

    def get_json(self, url: str) -> dict[str, Any]:
        request = Request(
            url,
            headers={"Accept": "application/json", "User-Agent": USER_AGENT},
            method="GET",
        )
        try:
            with urlopen(request, timeout=self.timeout_s) as response:
                body = _read_capped(response, self.max_bytes)
        except ToolError:
            raise
        except HTTPError as exc:
            raise ToolError("http_error", f"HTTP {exc.code} while reading a STAC document.", {"status": exc.code}) from exc
        except URLError as exc:
            raise ToolError("http_error", "The STAC request failed.", {"reason": str(exc.reason)}) from exc
        try:
            payload = json.loads(body)
        except json.JSONDecodeError as exc:
            raise ToolError("invalid_response", "STAC response was not JSON.") from exc
        if not isinstance(payload, dict):
            raise ToolError("invalid_response", "STAC response was not a JSON object.")
        return payload


def _read_capped(response: Any, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        block = response.read(65536)
        if not block:
            break
        total += len(block)
        if total > max_bytes:
            raise ToolError(
                "response_too_large",
                f"STAC response exceeded {max_bytes} bytes.",
                {"limit": max_bytes},
            )
        chunks.append(block)
    return b"".join(chunks)
