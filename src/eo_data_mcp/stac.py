"""Local static catalogues and remote STAC API item search."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, Protocol
from urllib.parse import quote, unquote, urlencode, urljoin, urlparse

from eo_data_mcp.assets import asset_summary
from eo_data_mcp.bbox import footprints, intersects
from eo_data_mcp.errors import ToolError
from eo_data_mcp.http import HttpClient, normalize_http_url
from eo_data_mcp.support import json_dict
from eo_data_mcp.temporal import parse_instant, ranges_overlap

_PROPERTY_KEYS = (
    "datetime",
    "start_datetime",
    "end_datetime",
    "created",
    "updated",
    "platform",
    "instruments",
    "constellation",
    "gsd",
    "eo:cloud_cover",
    "processing:level",
)


@dataclass(frozen=True)
class SearchQuery:
    collections: tuple[str, ...] | None
    bbox: tuple[float, ...] | None
    interval: tuple[datetime | None, datetime | None] | None
    datetime_text: str | None
    limit_requested: int
    limit_applied: int
    limit_capped: bool


class CatalogSource(Protocol):
    kind: Literal["local", "remote"]

    def list_collections(self) -> list[dict[str, Any]]: ...

    def search(self, query: SearchQuery) -> dict[str, Any]: ...

    def get_collection(self, collection_id: str) -> dict[str, Any]: ...

    def get_item(self, collection_id: str, item_id: str) -> dict[str, Any]: ...


class LocalCatalog:
    """A static STAC catalog on disk.

    A JSON file is opened only when its resolved path stays inside the
    catalogue root. A symlink that points elsewhere is refused.
    """

    kind: Literal["local", "remote"] = "local"

    def __init__(self, root: Path, collections: dict[str, dict[str, Any]], items: list[dict[str, Any]]) -> None:
        self.root = root
        self._collections = collections
        self._items = items

    @classmethod
    def load(cls, root: Path) -> LocalCatalog:
        root = root.resolve()
        catalog_path = root / "catalog.json"
        if not catalog_path.is_file():
            raise ToolError("catalog_not_found", f"No catalog.json in {root}.")
        _read_json(catalog_path, root)
        collection_dir = root / "collections"
        if not collection_dir.is_dir():
            raise ToolError("invalid_catalog", "The catalogue has no collections directory.")
        collections: dict[str, dict[str, Any]] = {}
        for path in sorted(collection_dir.glob("*.json")):
            document = _read_json(path, root)
            collection_id = document.get("id")
            if not isinstance(collection_id, str) or not collection_id:
                raise ToolError("invalid_catalog", f"{path.name} has no collection id.")
            collections[collection_id] = document
        items: list[dict[str, Any]] = []
        for collection_id in collections:
            item_dir = collection_dir / collection_id / "items"
            if not item_dir.is_dir():
                continue
            for path in sorted(item_dir.glob("*.json")):
                document = _read_json(path, root)
                item_id = document.get("id")
                if not isinstance(item_id, str) or not item_id:
                    raise ToolError("invalid_catalog", f"{path.name} has no item id.")
                document.setdefault("collection", collection_id)
                items.append(document)
        return cls(root, collections, items)

    def list_collections(self) -> list[dict[str, Any]]:
        summaries = [collection_summary(self._collections[key]) for key in sorted(self._collections)]
        return summaries

    def get_collection(self, collection_id: str) -> dict[str, Any]:
        try:
            return self._collections[collection_id]
        except KeyError as exc:
            raise ToolError("not_found", f"Collection {collection_id!r} was not found.") from exc

    def get_item(self, collection_id: str, item_id: str) -> dict[str, Any]:
        self.get_collection(collection_id)
        for item in self._items:
            if item.get("collection") == collection_id and item.get("id") == item_id:
                return item
        raise ToolError("not_found", f"Item {item_id!r} was not found in {collection_id!r}.")

    def search(self, query: SearchQuery) -> dict[str, Any]:
        warnings: list[str] = []
        matched: list[dict[str, Any]] = []
        query_parts = footprints(list(query.bbox)) if query.bbox is not None else []
        for item in self._items:
            collection_id = item.get("collection")
            if query.collections is not None and collection_id not in query.collections:
                continue
            if query.bbox is not None and not _bbox_hits(item, query_parts, warnings):
                continue
            if query.interval is not None and not _time_hits(item, query.interval, warnings):
                continue
            matched.append(item)
        matched.sort(key=lambda item: str(item.get("id") or ""))
        matched.sort(key=_datetime_key, reverse=True)
        page = matched[: query.limit_applied]
        return _page(
            query,
            [item_summary(item) for item in page],
            len(matched),
            warnings,
            truncated=len(matched) > len(page),
            next_href=None,
        )


class HttpCatalog:
    """STAC API item search. One page is read, and the body is size-capped."""

    kind: Literal["local", "remote"] = "remote"

    def __init__(self, base_url: str, client: HttpClient) -> None:
        self.base_url = normalize_http_url(base_url).rstrip("/")
        self._client = client

    def list_collections(self) -> list[dict[str, Any]]:
        payload = self._client.get_json(f"{self.base_url}/collections")
        documents = payload.get("collections")
        if not isinstance(documents, list):
            raise ToolError("invalid_response", "STAC /collections did not return a collections array.")
        summaries = [collection_summary(document) for document in documents if isinstance(document, dict)]
        summaries.sort(key=lambda document: str(document.get("id") or ""))
        return summaries

    def get_collection(self, collection_id: str) -> dict[str, Any]:
        return self._client.get_json(_collection_url(self.base_url, collection_id))

    def get_item(self, collection_id: str, item_id: str) -> dict[str, Any]:
        return self._client.get_json(_item_url(self.base_url, collection_id, item_id))

    def search(self, query: SearchQuery) -> dict[str, Any]:
        url = build_search_url(
            self.base_url,
            collections=query.collections,
            bbox=query.bbox,
            datetime=query.datetime_text,
            limit=query.limit_applied,
        )
        payload = self._client.get_json(url)
        features = payload.get("features")
        if not isinstance(features, list):
            raise ToolError("invalid_response", "STAC search response has no features array.")
        items = [feature for feature in features if isinstance(feature, dict)]
        if len(items) > query.limit_applied:
            items = items[: query.limit_applied]
        matched = _matched(payload, len(items))
        has_next, next_href = _next_link(payload.get("links"), url)
        truncated = matched > len(items) or has_next
        return _page(
            query,
            [item_summary(item) for item in items],
            matched,
            [],
            truncated=truncated,
            next_href=next_href,
        )


def open_catalog(catalog: str, *, timeout_s: float, max_bytes: int) -> CatalogSource:
    """Open a local ``catalog.json`` directory or a remote STAC API root."""
    text = catalog.strip()
    if text.lower().startswith(("http://", "https://")):
        return HttpCatalog(text, HttpClient(timeout_s=timeout_s, max_bytes=max_bytes))
    path = _local_root(text)
    if path.is_file():
        return LocalCatalog.load(path.parent if path.name == "catalog.json" else path)
    return LocalCatalog.load(path)


def build_search_url(
    base: str,
    *,
    collections: tuple[str, ...] | None,
    bbox: tuple[float, ...] | None,
    datetime: str | None,
    limit: int,
) -> str:
    """Build one STAC API item-search URL."""
    params: list[tuple[str, str]] = [("limit", str(limit))]
    if collections:
        params.append(("collections", ",".join(collections)))
    if bbox is not None:
        params.append(("bbox", ",".join(_format_number(value) for value in bbox)))
    if datetime:
        params.append(("datetime", datetime))
    return base.rstrip("/") + "/search?" + urlencode(params)


def collection_summary(document: dict[str, Any]) -> dict[str, Any]:
    extent = json_dict(document.get("extent"))
    spatial = json_dict(extent.get("spatial"))
    temporal = json_dict(extent.get("temporal"))
    return {
        "id": document.get("id"),
        "title": document.get("title") if isinstance(document.get("title"), str) else None,
        "license": document.get("license") if isinstance(document.get("license"), str) else None,
        "spatial": spatial.get("bbox") if isinstance(spatial.get("bbox"), list) else None,
        "temporal": temporal.get("interval") if isinstance(temporal.get("interval"), list) else None,
    }


def item_summary(item: dict[str, Any]) -> dict[str, Any]:
    properties = json_dict(item.get("properties"))
    assets = json_dict(item.get("assets"))
    geometry = item.get("geometry")
    return {
        "id": item.get("id"),
        "collection": item.get("collection"),
        "bbox": item.get("bbox") if isinstance(item.get("bbox"), list) else None,
        "geometry_type": geometry.get("type") if isinstance(geometry, dict) else None,
        "datetime": properties.get("datetime") if isinstance(properties.get("datetime"), str) else None,
        "assets": sorted(key for key in assets if isinstance(key, str)),
    }


def item_document(item: dict[str, Any], *, max_bytes: int) -> dict[str, Any]:
    properties = json_dict(item.get("properties"))
    selected = {key: properties[key] for key in _PROPERTY_KEYS if key in properties}
    assets = json_dict(item.get("assets"))
    summarized = {
        key: asset_summary(key, json_dict(asset), max_bytes=max_bytes)
        for key, asset in assets.items()
        if isinstance(asset, dict)
    }
    return {
        "id": item.get("id"),
        "collection": item.get("collection"),
        "stac_version": item.get("stac_version"),
        "bbox": item.get("bbox") if isinstance(item.get("bbox"), list) else None,
        "geometry": _bounded_geometry(item.get("geometry")),
        "properties": selected,
        "assets": summarized,
        "links": _bounded_links(item.get("links")),
    }


def _page(
    query: SearchQuery,
    items: list[dict[str, Any]],
    matched: int,
    warnings: list[str],
    *,
    truncated: bool,
    next_href: str | None,
) -> dict[str, Any]:
    return {
        "limit_requested": query.limit_requested,
        "limit_applied": query.limit_applied,
        "limit_capped": query.limit_capped,
        "number_returned": len(items),
        "number_matched": matched,
        "truncated": truncated,
        "next": next_href,
        "items": items,
        "warnings": warnings,
    }


def _bbox_hits(item: dict[str, Any], query_parts: list[tuple[float, float, float, float]], warnings: list[str]) -> bool:
    raw = item.get("bbox")
    item_id = str(item.get("id") or "")
    if not isinstance(raw, list):
        warnings.append(f"{item_id}: skipped, bbox is missing")
        return False
    try:
        numbers = [float(value) for value in raw]
    except (TypeError, ValueError):
        warnings.append(f"{item_id}: skipped, bbox is not numeric")
        return False
    parts = footprints(numbers)
    if not parts:
        warnings.append(f"{item_id}: skipped, bbox is not a valid longitude/latitude box")
        return False
    return any(intersects(left, right) for left in parts for right in query_parts)


def _time_hits(
    item: dict[str, Any],
    interval: tuple[datetime | None, datetime | None],
    warnings: list[str],
) -> bool:
    properties = json_dict(item.get("properties"))
    try:
        span = _item_interval(properties)
    except ToolError:
        warnings.append(f"{item.get('id')}: skipped, datetime is not RFC 3339")
        return False
    if span is None:
        warnings.append(f"{item.get('id')}: skipped, datetime is missing")
        return False
    return ranges_overlap(interval, span)


def _item_interval(properties: dict[str, Any]) -> tuple[datetime, datetime] | None:
    if isinstance(properties.get("datetime"), str):
        instant = parse_instant(properties["datetime"])
        return instant, instant
    start = properties.get("start_datetime")
    end = properties.get("end_datetime")
    if isinstance(start, str) and isinstance(end, str):
        return parse_instant(start), parse_instant(end)
    return None


def _datetime_key(item: dict[str, Any]) -> str:
    properties = json_dict(item.get("properties"))
    value = properties.get("datetime")
    if isinstance(value, str):
        return value
    return ""


def _matched(payload: dict[str, Any], returned: int) -> int:
    if isinstance(payload.get("numberMatched"), int) and not isinstance(payload.get("numberMatched"), bool):
        return int(payload["numberMatched"])
    context = payload.get("context")
    if isinstance(context, dict) and isinstance(context.get("matched"), int) and not isinstance(context.get("matched"), bool):
        return int(context["matched"])
    return returned


def _next_link(links: object, base: str) -> tuple[bool, str | None]:
    """Return whether a next page exists, and a safe absolute URL when one does."""
    if not isinstance(links, list):
        return False, None
    for link in links:
        if not isinstance(link, dict) or link.get("rel") != "next":
            continue
        href = link.get("href")
        if not isinstance(href, str) or not href.strip():
            return True, None
        joined = urljoin(base, href.strip())
        try:
            safe = normalize_http_url(joined)
        except ToolError:
            return True, None
        if len(safe) > 2000:
            return True, None
        return True, safe
    return False, None


def _collection_url(base: str, collection_id: str) -> str:
    return f"{base.rstrip('/')}/collections/{quote(collection_id, safe='')}"


def _item_url(base: str, collection_id: str, item_id: str) -> str:
    return f"{_collection_url(base, collection_id)}/items/{quote(item_id, safe='')}"


def _local_root(catalog: str) -> Path:
    if catalog.startswith("file://"):
        parsed = urlparse(catalog)
        return Path(unquote(parsed.path))
    return Path(catalog).expanduser()


def _read_json(path: Path, root: Path) -> dict[str, Any]:
    resolved = path.resolve()
    if not resolved.is_relative_to(root):
        raise ToolError("invalid_catalog", f"{path.name} resolves outside the catalogue root.")
    try:
        payload = json.loads(resolved.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ToolError("invalid_catalog", f"{path.name} is not JSON.") from exc
    except OSError as exc:
        raise ToolError("invalid_catalog", f"Could not read {path.name}.") from exc
    if not isinstance(payload, dict):
        raise ToolError("invalid_catalog", f"{path.name} is not a JSON object.")
    return payload


def _bounded_geometry(geometry: object) -> object:
    if geometry is None:
        return None
    if not isinstance(geometry, dict):
        return None
    encoded = json.dumps(geometry, separators=(",", ":"))
    if len(encoded) <= 65536:
        return geometry
    return {
        "type": geometry.get("type") if isinstance(geometry.get("type"), str) else None,
        "omitted": True,
        "reason": "geometry exceeded 65536 bytes",
    }


def _bounded_links(links: object) -> list[dict[str, str]]:
    if not isinstance(links, list):
        return []
    collected: list[dict[str, str]] = []
    for link in links:
        if not isinstance(link, dict):
            continue
        rel = link.get("rel")
        href = link.get("href")
        if not isinstance(rel, str) or not isinstance(href, str) or len(href) > 2000:
            continue
        collected.append({"rel": rel, "href": href})
        if len(collected) >= 50:
            break
    return collected


def _format_number(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    text = format(float(value), ".8f").rstrip("0").rstrip(".")
    return text or "0"

