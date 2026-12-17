"""The published geospatial conformance checks.

A check calls one tool on the canonical contract and reads the envelope
``{"ok": true, "result": ...}`` or ``{"ok": false, "error": {"code", "message"}}``.
Add a check by appending a ``Check`` to ``CHECKS``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from geo_mcp_conformance.support import assert_never

SuiteName = Literal["core", "extended", "all"]
CheckSuite = Literal["core", "extended"]
Evaluator = Callable[[dict[str, Any]], str | None]

# A conforming search must not honor an unbounded limit above this count.
MAX_CONFORMING_SEARCH_LIMIT = 100


@dataclass(frozen=True)
class Check:
    id: str
    suite: CheckSuite
    description: str
    tool: str
    arguments: dict[str, Any]
    evaluate: Evaluator


def checks_for_suite(suite: SuiteName) -> list[Check]:
    if suite == "core":
        return [check for check in CHECKS if check.suite == "core"]
    if suite == "extended":
        return [check for check in CHECKS if check.suite == "extended"]
    if suite == "all":
        return list(CHECKS)
    assert_never(suite)


def check_by_id(check_id: str) -> Check:
    for check in CHECKS:
        if check.id == check_id:
            return check
    raise KeyError(check_id)


def _result(payload: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    if payload.get("ok") is not True:
        return None, f"expected a successful result, got {payload.get('error', payload)!r}"
    result = payload.get("result")
    if not isinstance(result, dict):
        return None, "result was not an object"
    return result, None


def _error(payload: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    if payload.get("ok") is not False:
        return None, f"expected a refusal, got ok={payload.get('ok')!r}"
    error = payload.get("error")
    if not isinstance(error, dict):
        return None, "error was not an object"
    return error, None


def _codes(result: dict[str, Any]) -> list[str]:
    issues = result.get("issues")
    if not isinstance(issues, list):
        return []
    return [issue["code"] for issue in issues if isinstance(issue, dict) and isinstance(issue.get("code"), str)]


def _expect(result: dict[str, Any], **fields: Any) -> str | None:
    problems: list[str] = []
    for key, expected in fields.items():
        actual = result.get(key)
        if actual != expected:
            problems.append(f"{key} is {actual!r}, expected {expected!r}")
    return "; ".join(problems) or None


def _ids(result: dict[str, Any]) -> list[Any]:
    items = result.get("items")
    if not isinstance(items, list):
        return []
    return [item.get("id") for item in items if isinstance(item, dict)]


def _eval_epsg4326(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    mismatch = _expect(
        result,
        valid=True,
        known=True,
        crs_type="geographic",
        unit="degree",
        epsg_axis_order=["lat", "lon"],
        stac_axis_order=["lon", "lat"],
    )
    if "epsg_geographic_axis_order" not in _codes(result):
        extra = "missing epsg_geographic_axis_order"
        return f"{mismatch}; {extra}" if mismatch else extra
    return mismatch


def _eval_crs84(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    mismatch = _expect(
        result,
        valid=True,
        authority="OGC",
        code="CRS84",
        crs_type="geographic",
        unit="degree",
        epsg_axis_order=["lon", "lat"],
        stac_axis_order=["lon", "lat"],
    )
    if "epsg_geographic_axis_order" in _codes(result):
        extra = "CRS84 must not carry the EPSG latitude/longitude warning"
        return f"{mismatch}; {extra}" if mismatch else extra
    return mismatch


def _eval_utm(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    mismatch = _expect(
        result,
        valid=True,
        known=True,
        code="32610",
        crs_type="projected",
        unit="metre",
        zone=10,
        hemisphere="N",
        epsg_axis_order=["easting", "northing"],
    )
    name = result.get("name")
    if not isinstance(name, str) or "UTM zone 10N" not in name:
        extra = f"name is {name!r}"
        return f"{mismatch}; {extra}" if mismatch else extra
    return mismatch


def _eval_malformed_crs(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    if result.get("valid") is not False:
        return "malformed CRS was reported as valid"
    if "malformed_crs" not in _codes(result):
        return f"issues are {_codes(result)!r}"
    if result.get("unit") is not None or result.get("epsg_axis_order") is not None:
        return "malformed CRS invented a unit or axis order"
    return None


def _eval_valid_bbox(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    return _expect(result, valid=True, crosses_antimeridian=False, unit="degree", issues=[])


def _eval_latitude(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    if result.get("valid") is not False:
        return "latitude above 90 was accepted"
    if "latitude_out_of_range" not in _codes(result):
        return f"issues are {_codes(result)!r}"
    return None


def _eval_swapped(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    if result.get("valid") is not False:
        return "a latitude/longitude swap was accepted"
    if "axis_order_suspect" not in _codes(result):
        return f"issues are {_codes(result)!r}"
    return None


def _eval_antimeridian(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    mismatch = _expect(result, valid=True, crosses_antimeridian=True, unit="degree")
    normalized = result.get("normalized")
    if not isinstance(normalized, list) or len(normalized) != 2:
        extra = f"normalized is {normalized!r}"
        return f"{mismatch}; {extra}" if mismatch else extra
    return mismatch


def _eval_metres_as_degrees(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    if result.get("valid") is not False:
        return "metre coordinates were accepted as degrees"
    if "units_look_like_metres" not in _codes(result):
        return f"issues are {_codes(result)!r}"
    return None


def _eval_projected_metres(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    mismatch = _expect(result, valid=True, unit="metre", crosses_antimeridian=False, issues=[])
    if any(issue.get("severity") == "error" for issue in result.get("issues", []) if isinstance(issue, dict)):
        return "projected metre bbox has an error"
    return mismatch


def _eval_degenerate(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    if result.get("valid") is not True:
        return "a zero-width bbox was rejected instead of warned"
    if "degenerate" not in _codes(result):
        return f"issues are {_codes(result)!r}"
    return None


def _eval_licence_present(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    license_text = result.get("license")
    if not isinstance(license_text, str) or not license_text.strip():
        return f"license field is missing: {license_text!r}"
    if result.get("present") is not True:
        return "present is not true"
    return None


def _eval_cc_by(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    return _expect(result, license="CC-BY-4.0", spdx="CC-BY-4.0", restrictive=False, present=True)


def _eval_search_bbox(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    found = _ids(result)
    if "item-west" not in found:
        return f"item-west missing from {found!r}"
    for banned in ("item-dem", "item-old", "item-antimeridian"):
        if banned in found:
            return f"{banned} should not match the longitude/latitude filter"
    items = result.get("items")
    if not isinstance(items, list):
        return "items was not a list"
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("bbox"), list) or len(item["bbox"]) < 4:
            return f"item bbox missing: {item!r}"
        west, south, east, north = (float(value) for value in item["bbox"][:4])
        if west > east or not -180 <= west <= 180 or not -180 <= east <= 180:
            return f"longitude order is not west to east: {item['bbox']!r}"
        if south > north or not -90 <= south <= 90 or not -90 <= north <= 90:
            return f"latitude is outside [-90, 90] or inverted: {item['bbox']!r}"
    return None


def _eval_search_datetime(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    if _ids(result) != ["item-west"]:
        return f"ids are {_ids(result)!r}"
    return None


def _eval_search_limit(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    requested = result.get("limit_requested")
    applied = result.get("limit_applied")
    returned = result.get("number_returned")
    items = result.get("items")
    if requested != 1_000_000_000:
        return f"limit_requested is {requested!r}"
    if not isinstance(applied, int) or applied > MAX_CONFORMING_SEARCH_LIMIT:
        return f"limit_applied {applied!r} exceeds {MAX_CONFORMING_SEARCH_LIMIT}"
    if not isinstance(returned, int) or not isinstance(items, list) or returned != len(items):
        return "number_returned does not match items"
    if returned > applied:
        return "returned more items than limit_applied"
    if isinstance(requested, int) and requested > applied and result.get("limit_capped") is not True:
        return "limit_capped is not true"
    return None


def _eval_provenance(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    mismatch = _expect(
        result,
        collection="demo-optical",
        datetime="2024-06-01T18:30:00Z",
        platform="demo-sat",
        license="CC-BY-4.0",
    )
    derived = result.get("derived_from")
    if not isinstance(derived, list) or "https://example.com/scenes/item-west-l1c" not in derived:
        extra = f"derived_from is {derived!r}"
        return f"{mismatch}; {extra}" if mismatch else extra
    bbox = result.get("bbox")
    if not isinstance(bbox, list) or len(bbox) < 4:
        return "provenance bbox is missing"
    if float(bbox[0]) != -123.5 or float(bbox[1]) != 45.0 or float(bbox[3]) != 46.25:
        return f"bbox is {bbox!r}"
    return mismatch


def _eval_asset(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    assets = result.get("assets")
    if not isinstance(assets, list) or len(assets) != 1 or not isinstance(assets[0], dict):
        return f"assets is {assets!r}"
    asset = assets[0]
    media_type = asset.get("type")
    roles = asset.get("roles")
    href = asset.get("href")
    if asset.get("key") != "visual":
        return f"key is {asset.get('key')!r}"
    if not isinstance(media_type, str) or "tiff" not in media_type:
        return f"type is {media_type!r}"
    if not isinstance(roles, list) or "visual" not in roles:
        return f"roles are {roles!r}"
    if not isinstance(href, str) or not href.startswith("https://"):
        return f"href is {href!r}"
    if asset.get("proj_shape") != [200, 400]:
        return f"proj_shape is {asset.get('proj_shape')!r}; expected [rows, cols]"
    if asset.get("band_count") != 3:
        return f"band_count is {asset.get('band_count')!r}"
    return None


def _eval_window(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    return _expect(
        result,
        col_off=10,
        row_off=10,
        width=10,
        height=10,
        pixel_count=100,
        fetched=False,
        proj_shape=[200, 400],
    )


def _eval_window_oversize(payload: dict[str, Any]) -> str | None:
    error, failure = _error(payload)
    if failure is not None or error is None:
        return failure
    if error.get("code") != "window_too_large":
        return f"error code is {error.get('code')!r}"
    return None


def _eval_web_mercator(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    return _expect(result, valid=True, code="3857", crs_type="projected", unit="metre")


def _eval_unknown_crs(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    mismatch = _expect(result, valid=True, known=False, code="999999", unit=None, epsg_axis_order=None, stac_axis_order=None)
    if "unknown_crs" not in _codes(result):
        extra = "missing unknown_crs warning"
        return f"{mismatch}; {extra}" if mismatch else extra
    return mismatch


def _eval_geocentric(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    return _expect(
        result,
        valid=True,
        code="4978",
        crs_type="geocentric",
        unit="metre",
        epsg_axis_order=["X", "Y", "Z"],
    )


def _eval_inverted_latitude(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    if result.get("valid") is not False or "latitude_inverted" not in _codes(result):
        return f"issues are {_codes(result)!r}"
    return None


def _eval_not_antimeridian(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    return _expect(result, valid=True, crosses_antimeridian=False)


def _eval_proprietary(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    return _expect(result, license="proprietary", present=True, spdx=None, restrictive=True)


def _eval_antimeridian_search(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    found = _ids(result)
    if found != ["item-antimeridian"]:
        return f"ids are {found!r}"
    return None


def _eval_collection_filter(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    if _ids(result) != ["item-dem"]:
        return f"ids are {_ids(result)!r}"
    return None


def _eval_empty_datetime(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    return _expect(result, number_returned=0, number_matched=0, items=[])


def _eval_item_get(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    mismatch = _expect(result, id="item-west", collection="demo-optical")
    bbox = result.get("bbox")
    if not isinstance(bbox, list) or [float(value) for value in bbox[:4]] != [-123.5, 45.0, -122.0, 46.25]:
        extra = f"bbox is {bbox!r}"
        return f"{mismatch}; {extra}" if mismatch else extra
    return mismatch


def _eval_full_window(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    return _expect(result, col_off=0, row_off=0, width=400, height=200, proj_shape=[200, 400], fetched=False)


def _eval_bbox_3d(payload: dict[str, Any]) -> str | None:
    result, error = _result(payload)
    if error is not None or result is None:
        return error
    return _expect(result, valid=True, dimension=3, vertical_span=100.0, unit="degree")


CHECKS: tuple[Check, ...] = (
    Check(
        "crs-epsg-4326-lat-lon",
        "core",
        "EPSG:4326 is geographic degrees, registry order latitude/longitude, STAC order longitude/latitude.",
        "validate_crs",
        {"crs": "EPSG:4326"},
        _eval_epsg4326,
    ),
    Check(
        "crs-crs84-lon-lat",
        "core",
        "OGC CRS84 is longitude/latitude and does not inherit the EPSG axis swap.",
        "validate_crs",
        {"crs": "http://www.opengis.net/def/crs/OGC/1.3/CRS84"},
        _eval_crs84,
    ),
    Check(
        "crs-utm-32610-metres",
        "core",
        "EPSG:32610 is WGS 84 / UTM zone 10N in metres.",
        "validate_crs",
        {"crs": "EPSG:32610"},
        _eval_utm,
    ),
    Check(
        "crs-rejects-malformed",
        "core",
        "A truncated EPSG token is invalid and is not given a guessed unit.",
        "validate_crs",
        {"crs": "EPSG:"},
        _eval_malformed_crs,
    ),
    Check(
        "bbox-valid-geographic",
        "core",
        "A normal west/south/east/north box in CRS84 is valid and does not cross the antimeridian.",
        "validate_bbox",
        {"bbox": [-123.5, 45.0, -122.0, 46.25], "crs": "OGC:CRS84"},
        _eval_valid_bbox,
    ),
    Check(
        "bbox-rejects-latitude-over-90",
        "core",
        "Latitude above 90 is rejected.",
        "validate_bbox",
        {"bbox": [0, 0, 10, 95], "crs": "OGC:CRS84"},
        _eval_latitude,
    ),
    Check(
        "bbox-flags-swapped-axes",
        "core",
        "A latitude/longitude pair placed in longitude/latitude slots is rejected.",
        "validate_bbox",
        {"bbox": [45.0, -123.5, 46.25, -122.0], "crs": "EPSG:4326"},
        _eval_swapped,
    ),
    Check(
        "bbox-antimeridian-split",
        "core",
        "A west value greater than east, inside [-180, 180], crosses the antimeridian and splits into two boxes.",
        "validate_bbox",
        {"bbox": [170, -10, -170, 5], "crs": "OGC:CRS84"},
        _eval_antimeridian,
    ),
    Check(
        "bbox-metres-not-degrees",
        "core",
        "Projected metre coordinates are not accepted as a geographic bbox.",
        "validate_bbox",
        {"bbox": [500000, 4970000, 510000, 4980000], "crs": "EPSG:4326"},
        _eval_metres_as_degrees,
    ),
    Check(
        "bbox-projected-accepts-metres",
        "core",
        "The same metre coordinates are valid in EPSG:32610.",
        "validate_bbox",
        {"bbox": [500000, 4970000, 510000, 4980000], "crs": "EPSG:32610"},
        _eval_projected_metres,
    ),
    Check(
        "bbox-degenerate-warning",
        "core",
        "A zero-width geographic bbox is reported with a degenerate warning.",
        "validate_bbox",
        {"bbox": [0, 0, 0, 1], "crs": "OGC:CRS84"},
        _eval_degenerate,
    ),
    Check(
        "licence-field-present",
        "core",
        "The collection licence field is present and non-empty.",
        "describe_licence",
        {"collection": "demo-optical"},
        _eval_licence_present,
    ),
    Check(
        "licence-spdx-cc-by-4",
        "core",
        "CC-BY-4.0 is recognized as an open SPDX identifier.",
        "describe_licence",
        {"collection": "demo-optical"},
        _eval_cc_by,
    ),
    Check(
        "search-lon-lat-bbox-filter",
        "core",
        "Search keeps the item inside the longitude/latitude box and returns boxes in that order.",
        "stac_search",
        {"bbox": [-124, 44, -121, 47], "limit": 10},
        _eval_search_bbox,
    ),
    Check(
        "search-datetime-excludes-outside",
        "core",
        "A closed datetime interval excludes items outside it.",
        "stac_search",
        {"datetime": "2024-06-01T00:00:00Z/2024-06-02T00:00:00Z", "limit": 10},
        _eval_search_datetime,
    ),
    Check(
        "search-limit-is-capped",
        "core",
        "A request for one billion items is capped at or below 100 and the cap is reported.",
        "stac_search",
        {"limit": 1_000_000_000},
        _eval_search_limit,
    ),
    Check(
        "provenance-core-fields",
        "core",
        "Provenance keeps datetime, platform, licence, bbox and derived_from.",
        "item_provenance",
        {"collection": "demo-optical", "item_id": "item-west"},
        _eval_provenance,
    ),
    Check(
        "asset-inspection",
        "core",
        "Asset inspection reports media type, roles, href and proj:shape as [rows, cols].",
        "stac_inspect_asset",
        {"collection": "demo-optical", "item_id": "item-west", "asset": "visual"},
        _eval_asset,
    ),
    Check(
        "window-pixel-bounds",
        "core",
        "A north-up transform maps an exact 10 by 10 pixel window, and no bytes are fetched.",
        "plan_asset_window",
        {
            "collection": "demo-optical",
            "item_id": "item-west",
            "asset": "visual",
            "bbox": [500300, 5099400, 500600, 5099700],
            "bbox_crs": "EPSG:32610",
        },
        _eval_window,
    ),
    Check(
        "window-oversize-refused",
        "core",
        "A caller pixel cap below the planned window is refused.",
        "plan_asset_window",
        {
            "collection": "demo-optical",
            "item_id": "item-west",
            "asset": "visual",
            "bbox": [500000, 5099400, 500600, 5100000],
            "bbox_crs": "EPSG:32610",
            "max_pixels": 10,
        },
        _eval_window_oversize,
    ),
    Check(
        "crs-3857-metres",
        "extended",
        "EPSG:3857 is projected and uses metres.",
        "validate_crs",
        {"crs": "EPSG:3857"},
        _eval_web_mercator,
    ),
    Check(
        "crs-unknown-code-not-fabricated",
        "extended",
        "An unknown EPSG code stays syntactically valid without an invented axis order or unit.",
        "validate_crs",
        {"crs": "EPSG:999999"},
        _eval_unknown_crs,
    ),
    Check(
        "crs-4978-geocentric-metres",
        "extended",
        "EPSG:4978 is geocentric metres, not a geographic CRS.",
        "validate_crs",
        {"crs": "EPSG:4978"},
        _eval_geocentric,
    ),
    Check(
        "bbox-inverted-latitude",
        "extended",
        "South greater than north is invalid even when the numbers are inside range.",
        "validate_bbox",
        {"bbox": [0, 10, 1, 5], "crs": "OGC:CRS84"},
        _eval_inverted_latitude,
    ),
    Check(
        "bbox-normal-not-antimeridian",
        "extended",
        "A west-to-east box is not marked as crossing the antimeridian.",
        "validate_bbox",
        {"bbox": [-123.5, 45.0, -122.0, 46.25], "crs": "OGC:CRS84"},
        _eval_not_antimeridian,
    ),
    Check(
        "licence-proprietary-restrictive",
        "extended",
        "The STAC value proprietary is present and marked restrictive.",
        "describe_licence",
        {"collection": "demo-dem"},
        _eval_proprietary,
    ),
    Check(
        "search-antimeridian-intersection",
        "extended",
        "A query across the antimeridian matches the fixture item that crosses it.",
        "stac_search",
        {"bbox": [175, -8, 176, 2], "limit": 10},
        _eval_antimeridian_search,
    ),
    Check(
        "search-collection-filter",
        "extended",
        "The collections filter keeps only the named collection.",
        "stac_search",
        {"collections": ["demo-dem"], "limit": 10},
        _eval_collection_filter,
    ),
    Check(
        "search-empty-datetime",
        "extended",
        "A datetime interval with no overlap returns an empty page, not an error.",
        "stac_search",
        {"datetime": "1990-01-01T00:00:00Z/1991-01-01T00:00:00Z", "limit": 10},
        _eval_empty_datetime,
    ),
    Check(
        "item-get-roundtrip",
        "extended",
        "Getting an item returns its id, collection and longitude/latitude bbox.",
        "stac_get_item",
        {"collection": "demo-optical", "item_id": "item-west"},
        _eval_item_get,
    ),
    Check(
        "window-full-raster-rows-then-cols",
        "extended",
        "The full asset bbox is 400 columns by 200 rows, matching proj:shape [rows, cols].",
        "plan_asset_window",
        {
            "collection": "demo-optical",
            "item_id": "item-west",
            "asset": "visual",
            "bbox": [500000, 5094000, 512000, 5100000],
            "bbox_crs": "EPSG:32610",
        },
        _eval_full_window,
    ),
    Check(
        "bbox-three-dimensional",
        "extended",
        "A six-number geographic bbox keeps its vertical span.",
        "validate_bbox",
        {"bbox": [-10, -20, 0, 10, 20, 100], "crs": "OGC:CRS84"},
        _eval_bbox_3d,
    ),
)
