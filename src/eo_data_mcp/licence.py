"""Licence fields from STAC collection and item documents.

The JSON field stays ``license``, which is the STAC field name.
"""

from __future__ import annotations

from typing import Any

_OPEN = {
    "CC0-1.0",
    "CC-BY-4.0",
    "CC-BY-SA-4.0",
    "MIT",
    "Apache-2.0",
    "ODbL-1.0",
    "PDDL-1.0",
}
_RESTRICTED_SPDX = {
    "CC-BY-NC-4.0",
    "CC-BY-NC-SA-4.0",
}
_KNOWN = _OPEN | _RESTRICTED_SPDX
_BY_LOWER = {item.lower(): item for item in _KNOWN}

_URLS = {
    "https://creativecommons.org/licenses/by/4.0": "CC-BY-4.0",
    "https://creativecommons.org/licenses/by-sa/4.0": "CC-BY-SA-4.0",
    "https://creativecommons.org/licenses/by-nc/4.0": "CC-BY-NC-4.0",
    "https://creativecommons.org/licenses/by-nc-sa/4.0": "CC-BY-NC-SA-4.0",
    "https://creativecommons.org/publicdomain/zero/1.0": "CC0-1.0",
    "https://opendatacommons.org/licenses/odbl": "ODbL-1.0",
    "https://opendatacommons.org/licenses/pddl": "PDDL-1.0",
    "https://spdx.org/licenses/apache-2.0": "Apache-2.0",
    "https://spdx.org/licenses/mit": "MIT",
    "https://spdx.org/licenses/cc-by-4.0": "CC-BY-4.0",
    "https://spdx.org/licenses/cc0-1.0": "CC0-1.0",
}


def describe_licence_documents(
    collection: dict[str, Any],
    item: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Summarise the licence on a collection, with an optional item override."""
    collection_text = _text(collection.get("license"))
    item_text = None
    if item is not None:
        properties = item.get("properties")
        if isinstance(properties, dict):
            item_text = _text(properties.get("license"))
    if item_text is not None:
        raw = item_text
        source = "item"
    else:
        raw = collection_text
        source = "collection"
    spdx = normalize_spdx(raw)
    present = raw is not None
    return {
        "collection": collection.get("id"),
        "item_id": None if item is None else item.get("id"),
        "license": raw,
        "present": present,
        "spdx": spdx,
        "restrictive": _restrictive(raw, spdx),
        "source": source,
        "links": _license_links(collection) + ([] if item is None else _license_links(item)),
    }


def normalize_spdx(value: str | None) -> str | None:
    """Map a STAC licence string or a well-known URL onto an SPDX id."""
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    lowered = text.lower()
    if lowered in _BY_LOWER:
        return _BY_LOWER[lowered]
    if lowered.startswith("http://") or lowered.startswith("https://"):
        return _from_url(text)
    return None


def _from_url(value: str) -> str | None:
    trimmed = value.strip().split("#", 1)[0].split("?", 1)[0].rstrip("/")
    if trimmed.lower().endswith(".html"):
        trimmed = trimmed[:-5]
    lowered = trimmed.lower()
    for prefix, spdx in _URLS.items():
        if lowered == prefix or lowered.startswith(prefix + "/"):
            return spdx
    marker = "/licenses/"
    if marker in lowered:
        token = lowered.rsplit(marker, 1)[1].strip("/")
        return _BY_LOWER.get(token)
    return None


def _restrictive(_raw: str | None, spdx: str | None) -> bool:
    return spdx not in _OPEN


def _text(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    if not stripped:
        return None
    return stripped


def _license_links(document: dict[str, Any]) -> list[dict[str, str]]:
    links = document.get("links")
    if not isinstance(links, list):
        return []
    collected: list[dict[str, str]] = []
    for link in links:
        if not isinstance(link, dict) or link.get("rel") != "license":
            continue
        href = link.get("href")
        if not isinstance(href, str) or not href.strip():
            continue
        collected.append({"rel": "license", "href": href.strip()[:2000]})
        if len(collected) >= 20:
            break
    return collected
