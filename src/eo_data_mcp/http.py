"""Bounded HTTP GET for public STAC API documents."""

from __future__ import annotations

import json
from http.client import HTTPException
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from eo_data_mcp import __version__
from eo_data_mcp.errors import ToolError

USER_AGENT = f"eo-data-mcp/{__version__} (+https://github.com/Priahi/eo-data-mcp)"
_CHUNK = 65536
_TIMEOUT_STATUS = frozenset({408, 504})


class _PublicHttpRedirect(HTTPRedirectHandler):
    """Follow redirects that stay on http or https and carry no userinfo."""

    max_redirs = 5

    def redirect_request(
        self,
        req: Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> Request | None:
        try:
            normalize_http_url(newurl)
        except ToolError:
            fp.close()
            raise
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class HttpClient:
    """Read one JSON document and stop once ``max_bytes`` is exceeded."""

    def __init__(self, *, timeout_s: float, max_bytes: int) -> None:
        if timeout_s <= 0:
            raise ValueError("timeout_s must be positive")
        if max_bytes < 1:
            raise ValueError("max_bytes must be positive")
        self.timeout_s = timeout_s
        self.max_bytes = max_bytes
        self._opener = build_opener(_PublicHttpRedirect)

    def get_json(self, url: str) -> dict[str, Any]:
        request = Request(
            normalize_http_url(url),
            headers={
                "Accept": "application/geo+json, application/json",
                "User-Agent": USER_AGENT,
            },
            method="GET",
        )
        try:
            with self._opener.open(request, timeout=self.timeout_s) as response:
                body = _read_capped(response, self.max_bytes)
        except ToolError:
            raise
        except HTTPError as exc:
            raise _from_http_error(exc, self.timeout_s) from exc
        except URLError as exc:
            raise _from_url_error(exc, self.timeout_s) from exc
        except TimeoutError as exc:
            raise _timeout(self.timeout_s) from exc
        except (OSError, HTTPException) as exc:
            raise _network(exc) from exc
        try:
            payload = json.loads(body)
        except json.JSONDecodeError as exc:
            raise ToolError("invalid_response", "STAC response was not JSON.") from exc
        if not isinstance(payload, dict):
            raise ToolError("invalid_response", "STAC response was not a JSON object.")
        return payload


def normalize_http_url(url: str) -> str:
    """Return ``url`` when it is an http(s) URL with a host and no userinfo."""
    text = url.strip()
    parsed = urlparse(text)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ToolError("http_error", "STAC URL must use http or https and include a host.")
    if parsed.username is not None or parsed.password is not None:
        raise ToolError("http_error", "STAC URL must not include a username or password.")
    prefix, separator, rest = text.partition("://")
    if separator and prefix.lower() == parsed.scheme and prefix != parsed.scheme:
        return parsed.scheme + separator + rest
    return text


def _from_http_error(exc: HTTPError, timeout_s: float) -> ToolError:
    status = int(exc.code)
    if status == 429:
        details: dict[str, Any] = {"status": status}
        retry = _retry_after(exc)
        if retry is not None:
            details["retry_after"] = retry
        return ToolError(
            "upstream_rate_limited",
            "The STAC API refused the request because its rate limit is full.",
            details,
        )
    if status in _TIMEOUT_STATUS:
        return ToolError(
            "timeout",
            f"The STAC API timed out with HTTP {status}.",
            {"status": status, "timeout_s": timeout_s},
        )
    return ToolError(
        "http_error",
        f"HTTP {status} while reading a STAC document.",
        {"status": status},
    )


def _from_url_error(exc: URLError, timeout_s: float) -> ToolError:
    if isinstance(exc.reason, TimeoutError):
        return _timeout(timeout_s)
    return _network(exc.reason)


def _timeout(timeout_s: float) -> ToolError:
    return ToolError(
        "timeout",
        f"The STAC request exceeded {timeout_s:g} seconds.",
        {"timeout_s": timeout_s},
    )


def _network(reason: object) -> ToolError:
    text = str(reason).strip() or "connection failed"
    if len(text) > 300:
        text = text[:300]
    return ToolError(
        "network_error",
        "The STAC request failed before a document was read.",
        {"reason": text},
    )


def _retry_after(exc: HTTPError) -> str | None:
    headers = exc.headers
    if headers is None:
        return None
    raw = headers.get("Retry-After")
    if not isinstance(raw, str):
        return None
    text = " ".join(raw.split())
    if not text:
        return None
    return text[:64]


def _read_capped(response: Any, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        block = response.read(_CHUNK)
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
