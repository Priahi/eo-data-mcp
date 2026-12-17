"""Provenance fields copied from a STAC item and its collection."""

from __future__ import annotations

from typing import Any

from eo_data_mcp.licence import describe_licence_documents
from eo_data_mcp.support import json_dict


def provenance_from_documents(collection: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
    """Build a bounded provenance record. Unknown properties are left out."""
    properties = json_dict(item.get("properties"))
    geometry = item.get("geometry")
    licence = describe_licence_documents(collection, item)
    return {
        "id": item.get("id"),
        "collection": item.get("collection") or collection.get("id"),
        "bbox": item.get("bbox") if isinstance(item.get("bbox"), list) else None,
        "geometry_type": geometry.get("type") if isinstance(geometry, dict) else None,
        "datetime": _string(properties.get("datetime")),
        "start_datetime": _string(properties.get("start_datetime")),
        "end_datetime": _string(properties.get("end_datetime")),
        "created": _string(properties.get("created")),
        "updated": _string(properties.get("updated")),
        "platform": _string(properties.get("platform")),
        "instruments": _instruments(properties.get("instruments")),
        "constellation": _string(properties.get("constellation")),
        "gsd": _number(properties.get("gsd")),
        "eo_cloud_cover": _number(properties.get("eo:cloud_cover")),
        "processing_level": _string(properties.get("processing:level")),
        "providers": _providers(collection.get("providers")),
        "license": licence["license"],
        "derived_from": _derived_from(item.get("links")),
        "asset_keys": _asset_keys(item.get("assets")),
    }


def _instruments(value: object) -> list[str]:
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    if not isinstance(value, list):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def _providers(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    collected: list[dict[str, Any]] = []
    for provider in value[:20]:
        if not isinstance(provider, dict):
            continue
        entry: dict[str, Any] = {}
        if isinstance(provider.get("name"), str):
            entry["name"] = provider["name"]
        roles = provider.get("roles")
        if isinstance(roles, list):
            entry["roles"] = [role for role in roles if isinstance(role, str)]
        if isinstance(provider.get("url"), str):
            entry["url"] = provider["url"]
        if entry:
            collected.append(entry)
    return collected


def _derived_from(links: object) -> list[str]:
    if not isinstance(links, list):
        return []
    hrefs: list[str] = []
    for link in links:
        if not isinstance(link, dict) or link.get("rel") != "derived_from":
            continue
        href = link.get("href")
        if isinstance(href, str) and href.strip():
            hrefs.append(href.strip()[:2000])
    return hrefs


def _asset_keys(assets: object) -> list[str]:
    if not isinstance(assets, dict):
        return []
    return sorted(key for key in assets if isinstance(key, str))


def _string(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _number(value: object) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value
