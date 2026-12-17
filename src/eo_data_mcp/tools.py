"""MCP tool definitions. Handlers return result objects and raise ToolError."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from eo_data_mcp.assets import asset_summary
from eo_data_mcp.bbox import validate_bbox
from eo_data_mcp.context import Context
from eo_data_mcp.crs import parse_crs
from eo_data_mcp.errors import ToolError
from eo_data_mcp.licence import describe_licence_documents
from eo_data_mcp.provenance import provenance_from_documents
from eo_data_mcp.stac import CatalogSource, SearchQuery, item_document
from eo_data_mcp.support import assert_never, json_dict
from eo_data_mcp.temporal import parse_interval
from eo_data_mcp.window import plan_window

JsonType = Literal["string", "integer", "array"]


@dataclass(frozen=True)
class Param:
    name: str
    json_type: JsonType
    description: str
    required: bool = False
    item_type: str | None = None


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    params: tuple[Param, ...]
    handler: Callable[[dict[str, Any], Context], dict[str, Any]]


def tool_descriptors() -> list[dict[str, Any]]:
    return [
        {
            "name": tool.name,
            "description": tool.description,
            "inputSchema": _schema(tool.params),
        }
        for tool in TOOLS
    ]


def invoke(name: str, arguments: object, ctx: Context) -> dict[str, Any]:
    """Run one tool and wrap the outcome in the conformance envelope."""
    try:
        result = call_tool(name, arguments, ctx)
    except ToolError as exc:
        return {"ok": False, "error": exc.payload()}
    return {"ok": True, "result": result}


def call_tool(name: str, arguments: object, ctx: Context) -> dict[str, Any]:
    tool = _TOOLS_BY_NAME.get(name)
    if tool is None:
        raise ToolError("unknown_tool", f"Unknown tool {name}.")
    cleaned = _validate_arguments(tool, arguments)
    return tool.handler(cleaned, ctx)


def _stac_list_collections(arguments: dict[str, Any], ctx: Context) -> dict[str, Any]:
    del arguments
    catalog = _catalog(ctx)
    return {"source": catalog.kind, "collections": catalog.list_collections()}


def _stac_search(arguments: dict[str, Any], ctx: Context) -> dict[str, Any]:
    bbox_values = _search_bbox(arguments.get("bbox"))
    datetime_text = arguments.get("datetime")
    interval = parse_interval(datetime_text) if isinstance(datetime_text, str) else None
    collections = _search_collections(arguments.get("collections"))
    requested, applied, capped = _resolve_limit(arguments, ctx)
    catalog = _catalog(ctx)
    query = SearchQuery(
        collections=collections,
        bbox=bbox_values,
        interval=interval,
        datetime_text=datetime_text if isinstance(datetime_text, str) else None,
        limit_requested=requested,
        limit_applied=applied,
        limit_capped=capped,
    )
    return catalog.search(query)


def _stac_get_item(arguments: dict[str, Any], ctx: Context) -> dict[str, Any]:
    catalog = _catalog(ctx)
    item = catalog.get_item(arguments["collection"], arguments["item_id"])
    return item_document(item, max_bytes=ctx.config.max_bytes)


def _stac_inspect_asset(arguments: dict[str, Any], ctx: Context) -> dict[str, Any]:
    catalog = _catalog(ctx)
    item = catalog.get_item(arguments["collection"], arguments["item_id"])
    assets = json_dict(item.get("assets"))
    selected = _select_assets(assets, arguments.get("asset"))
    return {
        "id": item.get("id"),
        "collection": item.get("collection"),
        "assets": [
            asset_summary(key, asset, max_bytes=ctx.config.max_bytes)
            for key, asset in selected
        ],
    }


def _validate_crs(arguments: dict[str, Any], ctx: Context) -> dict[str, Any]:
    del ctx
    return parse_crs(arguments["crs"]).as_dict()


def _validate_bbox_tool(arguments: dict[str, Any], ctx: Context) -> dict[str, Any]:
    del ctx
    crs = arguments.get("crs", "OGC:CRS84")
    return validate_bbox(arguments["bbox"], crs)


def _describe_licence(arguments: dict[str, Any], ctx: Context) -> dict[str, Any]:
    catalog = _catalog(ctx)
    collection = catalog.get_collection(arguments["collection"])
    item = None
    if "item_id" in arguments:
        item = catalog.get_item(arguments["collection"], arguments["item_id"])
    return describe_licence_documents(collection, item)


def _item_provenance(arguments: dict[str, Any], ctx: Context) -> dict[str, Any]:
    catalog = _catalog(ctx)
    collection = catalog.get_collection(arguments["collection"])
    item = catalog.get_item(arguments["collection"], arguments["item_id"])
    return provenance_from_documents(collection, item)


def _plan_asset_window(arguments: dict[str, Any], ctx: Context) -> dict[str, Any]:
    catalog = _catalog(ctx)
    item = catalog.get_item(arguments["collection"], arguments["item_id"])
    assets = json_dict(item.get("assets"))
    selected = _select_assets(assets, arguments["asset"])
    key, asset = selected[0]
    requested = arguments.get("max_pixels")
    ceiling = ctx.config.max_window_pixels
    applied = ceiling if requested is None else min(int(requested), ceiling)
    planned = plan_window(
        asset,
        [float(value) for value in arguments["bbox"]],
        arguments.get("bbox_crs"),
        max_pixels=applied,
        max_bytes=ctx.config.max_bytes,
        max_pixels_requested=int(requested) if requested is not None else None,
        server_max_pixels=ceiling,
    )
    planned["collection"] = arguments["collection"]
    planned["item_id"] = arguments["item_id"]
    planned["asset"] = key
    return planned


def _server_limits(arguments: dict[str, Any], ctx: Context) -> dict[str, Any]:
    del arguments
    return ctx.config.limits()


def _catalog(ctx: Context) -> CatalogSource:
    """Return the configured catalogue and count one read against the rate limit."""
    catalog = ctx.require_catalog()
    ctx.charge()
    return catalog


def _search_bbox(bbox: object) -> tuple[float, ...] | None:
    if bbox is None:
        return None
    report = validate_bbox(bbox, "OGC:CRS84")
    if report["valid"] is not True or not isinstance(bbox, (list, tuple)):
        raise ToolError(
            "invalid_bbox",
            "Search bbox must be longitude, latitude in CRS84 order.",
            {"issues": report["issues"]},
        )
    return tuple(float(value) for value in bbox)


def _search_collections(value: object) -> tuple[str, ...] | None:
    if value is None:
        return None
    if not isinstance(value, list):
        raise ToolError("invalid_arguments", "collections must be an array of strings.")
    names: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ToolError("invalid_arguments", "collections entries must be non-empty strings.")
        if "," in item:
            raise ToolError(
                "invalid_arguments",
                "Collection ids must not contain commas. The STAC search query joins them with commas.",
            )
        names.append(item)
    return tuple(names)


def _select_assets(assets: dict[str, Any], key: str | None) -> list[tuple[str, dict[str, Any]]]:
    if key is None:
        selected = [(name, asset) for name, asset in assets.items() if isinstance(name, str) and isinstance(asset, dict)]
        selected.sort(key=lambda pair: pair[0])
        return selected
    asset = assets.get(key)
    if not isinstance(asset, dict):
        raise ToolError("asset_not_found", f"Asset {key!r} was not found on the item.")
    return [(key, asset)]


def _resolve_limit(arguments: dict[str, Any], ctx: Context) -> tuple[int, int, bool]:
    if "limit" not in arguments:
        applied = ctx.config.max_items
        return applied, applied, False
    requested = int(arguments["limit"])
    if requested > ctx.config.max_items:
        return requested, ctx.config.max_items, True
    return requested, requested, False


def _schema(params: tuple[Param, ...]) -> dict[str, Any]:
    properties: dict[str, Any] = {}
    required: list[str] = []
    for param in params:
        prop: dict[str, Any] = {"type": param.json_type, "description": param.description}
        if param.item_type is not None:
            prop["items"] = {"type": param.item_type}
        properties[param.name] = prop
        if param.required:
            required.append(param.name)
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": required,
    }


def _validate_arguments(tool: Tool, arguments: object) -> dict[str, Any]:
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise ToolError("invalid_arguments", "arguments must be an object.")
    known = {param.name for param in tool.params}
    unknown = sorted(set(arguments) - known)
    if unknown:
        raise ToolError("invalid_arguments", "Unknown arguments: " + ", ".join(unknown) + ".")
    for param in tool.params:
        if param.name not in arguments:
            if param.required:
                raise ToolError("invalid_arguments", f"Missing argument {param.name}.")
            continue
        _check_type(param, arguments[param.name])
    return arguments


def _check_type(param: Param, value: object) -> None:
    kind = param.json_type
    if kind == "string":
        if not isinstance(value, str) or not value.strip():
            raise ToolError("invalid_arguments", f"{param.name} must be a non-empty string.")
        return
    if kind == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ToolError("invalid_arguments", f"{param.name} must be an integer.")
        if value < 1:
            raise ToolError("invalid_arguments", f"{param.name} must be >= 1.")
        return
    if kind == "array":
        if not isinstance(value, list):
            raise ToolError("invalid_arguments", f"{param.name} must be an array.")
        if param.item_type == "string" and not all(isinstance(item, str) and item.strip() for item in value):
            raise ToolError("invalid_arguments", f"{param.name} must be an array of non-empty strings.")
        if param.item_type == "number":
            for item in value:
                if isinstance(item, bool) or not isinstance(item, (int, float)):
                    raise ToolError("invalid_arguments", f"{param.name} must be an array of numbers.")
        return
    assert_never(kind)


TOOLS: tuple[Tool, ...] = (
    Tool(
        name="stac_list_collections",
        description="List collections in the configured STAC catalogue, including the license field.",
        params=(),
        handler=_stac_list_collections,
    ),
    Tool(
        name="stac_search",
        description=(
            "Search items. bbox is [west, south, east, north] in longitude/latitude. "
            "datetime is a STAC interval. limit is capped by the server. "
            "One page is returned. next is set when the API provides another page."
        ),
        params=(
            Param("collections", "array", "Collection ids to keep.", item_type="string"),
            Param("bbox", "array", "Search bbox in longitude, latitude order.", item_type="number"),
            Param("datetime", "string", "STAC datetime or interval, inclusive, with a timezone."),
            Param("limit", "integer", "Maximum items to return. The server may lower it."),
        ),
        handler=_stac_search,
    ),
    Tool(
        name="stac_get_item",
        description="Fetch one STAC item and return a bounded metadata view. Assets are not downloaded.",
        params=(
            Param("collection", "string", "Collection id.", required=True),
            Param("item_id", "string", "Item id.", required=True),
        ),
        handler=_stac_get_item,
    ),
    Tool(
        name="stac_inspect_asset",
        description="Describe asset media type, roles, projection and an estimated byte size. Does not download the asset.",
        params=(
            Param("collection", "string", "Collection id.", required=True),
            Param("item_id", "string", "Item id.", required=True),
            Param("asset", "string", "Asset key. Omit to inspect every asset on the item."),
        ),
        handler=_stac_inspect_asset,
    ),
    Tool(
        name="validate_crs",
        description=(
            "Check an EPSG or OGC CRS identifier. Reports registry axis order and the longitude/latitude "
            "order used by STAC. Unknown codes are not assigned a guessed unit."
        ),
        params=(Param("crs", "string", "CRS reference, for example EPSG:4326 or OGC:CRS84.", required=True),),
        handler=_validate_crs,
    ),
    Tool(
        name="validate_bbox",
        description=(
            "Check a bbox for axis order, units, range and the antimeridian. "
            "Geographic boxes are [west, south, east, north]. Default CRS is OGC:CRS84."
        ),
        params=(
            Param("bbox", "array", "Two or three dimensional bbox.", required=True, item_type="number"),
            Param("crs", "string", "CRS of the bbox. Defaults to OGC:CRS84."),
        ),
        handler=_validate_bbox_tool,
    ),
    Tool(
        name="describe_licence",
        description="Read the STAC license field and report whether it is a known open SPDX licence.",
        params=(
            Param("collection", "string", "Collection id.", required=True),
            Param("item_id", "string", "Optional item id. An item license property overrides the collection."),
        ),
        handler=_describe_licence,
    ),
    Tool(
        name="item_provenance",
        description="Return datetime, platform, processing level, providers, licence and derived_from links for one item.",
        params=(
            Param("collection", "string", "Collection id.", required=True),
            Param("item_id", "string", "Item id.", required=True),
        ),
        handler=_item_provenance,
    ),
    Tool(
        name="plan_asset_window",
        description=(
            "Map a bbox in the asset CRS to a pixel window using proj:shape [rows, cols] and proj:transform. "
            "Refuses windows above the pixel or byte cap. Does not download pixels; fetched is always false."
        ),
        params=(
            Param("collection", "string", "Collection id.", required=True),
            Param("item_id", "string", "Item id.", required=True),
            Param("asset", "string", "Asset key.", required=True),
            Param("bbox", "array", "Window bbox in bbox_crs.", required=True, item_type="number"),
            Param("bbox_crs", "string", "CRS of bbox. Defaults to the asset CRS."),
            Param("max_pixels", "integer", "Optional tighter pixel cap. Cannot raise the server cap."),
        ),
        handler=_plan_asset_window,
    ),
    Tool(
        name="server_limits",
        description="Return the active search, byte, window and rate limits. Does not read the catalogue.",
        params=(),
        handler=_server_limits,
    ),
)

_TOOLS_BY_NAME = {tool.name: tool for tool in TOOLS}
