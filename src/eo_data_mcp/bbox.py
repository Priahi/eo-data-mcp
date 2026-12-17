"""Bounding-box checks for geographic and projected coordinates.

Geographic boxes use STAC order: west, south, east, north. A west value
greater than east, with both longitudes inside [-180, 180], crosses the
antimeridian and is valid. Latitude must still run south to north.
"""

from __future__ import annotations

import math
from typing import Any

from eo_data_mcp.crs import CrsInfo, Issue, parse_crs
from eo_data_mcp.support import assert_never


def validate_bbox(bbox: object, crs: str = "OGC:CRS84") -> dict[str, Any]:
    """Validate ``bbox`` in ``crs`` and return a JSON-ready report."""
    parsed = parse_crs(crs)
    numbers, structural = _numbers(bbox)
    issues: list[Issue] = list(structural)
    if parsed.valid is False:
        issues.extend(parsed.issues)
        return _report(parsed, numbers, issues, crosses=False, normalized=[])

    if numbers is None:
        return _report(parsed, None, issues, crosses=False, normalized=[])

    if not parsed.known or parsed.crs_type is None:
        return _unknown_crs_box(parsed, numbers, issues)

    crs_type = parsed.crs_type
    if crs_type == "geographic" or crs_type == "geographic_3d":
        return _geographic(parsed, numbers, issues)
    if crs_type == "projected":
        return _projected(parsed, numbers, issues)
    if crs_type == "geocentric":
        return _ordered_cartesian(parsed, numbers, issues, unit=parsed.unit)
    assert_never(crs_type)


def footprints(bbox: list[float]) -> list[tuple[float, float, float, float]]:
    """Split a WGS84 bbox into non-wrapping rectangles, or return nothing if it is invalid."""
    report = validate_bbox(bbox, "OGC:CRS84")
    if report["valid"] is not True:
        return []
    parts: list[tuple[float, float, float, float]] = []
    for part in report["normalized"]:
        parts.append((float(part[0]), float(part[1]), float(part[2]), float(part[3])))
    return parts


def intersects(
    left: tuple[float, float, float, float],
    right: tuple[float, float, float, float],
) -> bool:
    """True when two closed rectangles touch or overlap."""
    return not (
        left[2] < right[0]
        or right[2] < left[0]
        or left[3] < right[1]
        or right[3] < left[1]
    )


def _numbers(bbox: object) -> tuple[list[float] | None, list[Issue]]:
    if not isinstance(bbox, (list, tuple)):
        return None, [Issue("error", "wrong_length", "bbox must be an array of 4 or 6 numbers.")]
    if len(bbox) not in {4, 6}:
        return None, [Issue("error", "wrong_length", "bbox must contain 4 numbers, or 6 for a vertical span.")]
    numbers: list[float] = []
    for value in bbox:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            return None, [Issue("error", "non_numeric", "bbox values must be finite numbers.")]
        numbers.append(float(value))
    return numbers, []


def _geographic(parsed: CrsInfo, numbers: list[float], issues: list[Issue]) -> dict[str, Any]:
    minx, miny, maxx, maxy, minz, maxz = _unpack(numbers)
    vertical = _vertical_issues(minz, maxz)
    if _looks_swapped(minx, miny, maxx, maxy):
        issues.append(
            Issue(
                "error",
                "axis_order_suspect",
                "Latitude values fall outside [-90, 90] while the other pair fits that range. "
                "STAC order is [west, south, east, north].",
            )
        )
        return _report(parsed, numbers, issues, crosses=False, normalized=[])
    peak = max(abs(minx), abs(miny), abs(maxx), abs(maxy))
    if peak > 360:
        issues.append(
            Issue(
                "error",
                "units_look_like_metres",
                "Coordinates are far outside the degree range. A projected box in metres was likely sent as degrees.",
            )
        )
        return _report(parsed, numbers, issues, crosses=False, normalized=[])
    if abs(miny) > 90 or abs(maxy) > 90:
        issues.append(Issue("error", "latitude_out_of_range", "Latitude must be inside [-90, 90]."))
    if miny > maxy:
        issues.append(Issue("error", "latitude_inverted", "South must be less than or equal to north."))
    if any(issue.severity == "error" for issue in issues):
        return _report(parsed, numbers, issues + vertical, crosses=False, normalized=[])

    crosses = minx > maxx
    if crosses:
        if minx < -180 or maxx > 180 or minx > 180 or maxx < -180:
            issues.append(Issue("error", "longitude_out_of_range", "Longitude must be inside [-180, 180]."))
            return _report(parsed, numbers, issues + vertical, crosses=False, normalized=[])
        normalized = [[minx, miny, 180.0, maxy], [-180.0, miny, maxx, maxy]]
        width = (180.0 - minx) + (maxx - (-180.0))
    else:
        if minx < -180 or maxx > 180:
            issues.append(Issue("error", "longitude_out_of_range", "Longitude must be inside [-180, 180]."))
            return _report(parsed, numbers, issues + vertical, crosses=False, normalized=[])
        normalized = [[minx, miny, maxx, maxy]]
        width = maxx - minx
    height = maxy - miny
    if width == 0 or height == 0:
        issues.append(Issue("warning", "degenerate", "The bbox has zero width or zero height."))
    issues.extend(vertical)
    if any(issue.severity == "error" for issue in issues):
        return _report(parsed, numbers, issues, crosses=False, normalized=[])
    return _report(
        parsed,
        numbers,
        issues,
        crosses=crosses,
        normalized=normalized,
        width=width,
        height=height,
        vertical_span=None if minz is None or maxz is None else maxz - minz,
    )


def _projected(parsed: CrsInfo, numbers: list[float], issues: list[Issue]) -> dict[str, Any]:
    minx, miny, maxx, maxy, minz, maxz = _unpack(numbers)
    issues.extend(_vertical_issues(minz, maxz))
    if minx > maxx or miny > maxy:
        issues.append(Issue("error", "axis_inverted", "Projected min values must be less than or equal to max values."))
        return _report(parsed, numbers, issues, crosses=False, normalized=[])
    width = maxx - minx
    height = maxy - miny
    peak = max(abs(minx), abs(miny), abs(maxx), abs(maxy))
    if peak <= 180:
        issues.append(
            Issue(
                "warning",
                "units_look_like_degrees",
                "Values sit inside the degree range while the CRS is projected and uses metres.",
            )
        )
    if parsed.zone is not None:
        if minx < 100_000 or maxx > 900_000:
            issues.append(
                Issue(
                    "warning",
                    "utm_easting_unusual",
                    "UTM easting is usually between 100000 and 900000 metres.",
                )
            )
        if miny < 0 or maxy > 10_000_000:
            issues.append(
                Issue(
                    "warning",
                    "utm_northing_unusual",
                    "UTM northing is usually between 0 and 10000000 metres.",
                )
            )
    if width == 0 or height == 0:
        issues.append(Issue("warning", "degenerate", "The bbox has zero width or zero height."))
    if any(issue.severity == "error" for issue in issues):
        return _report(parsed, numbers, issues, crosses=False, normalized=[])
    return _report(
        parsed,
        numbers,
        issues,
        crosses=False,
        normalized=[[minx, miny, maxx, maxy]],
        width=width,
        height=height,
        vertical_span=None if minz is None or maxz is None else maxz - minz,
    )


def _ordered_cartesian(
    parsed: CrsInfo,
    numbers: list[float],
    issues: list[Issue],
    *,
    unit: str | None,
) -> dict[str, Any]:
    del unit
    minx, miny, maxx, maxy, minz, maxz = _unpack(numbers)
    issues.extend(_vertical_issues(minz, maxz))
    if minx > maxx or miny > maxy:
        issues.append(Issue("error", "axis_inverted", "Min values must be less than or equal to max values."))
        return _report(parsed, numbers, issues, crosses=False, normalized=[])
    width = maxx - minx
    height = maxy - miny
    if width == 0 or height == 0:
        issues.append(Issue("warning", "degenerate", "The bbox has zero width or zero height."))
    return _report(
        parsed,
        numbers,
        issues,
        crosses=False,
        normalized=[[minx, miny, maxx, maxy]],
        width=width,
        height=height,
        vertical_span=None if minz is None or maxz is None else maxz - minz,
    )


def _unknown_crs_box(parsed: CrsInfo, numbers: list[float], issues: list[Issue]) -> dict[str, Any]:
    minx, miny, maxx, maxy, minz, maxz = _unpack(numbers)
    issues.append(
        Issue(
            "warning",
            "unknown_crs_bounds_not_checked",
            "CRS units are unknown, so degree and metre ranges were not checked.",
        )
    )
    issues.extend(_vertical_issues(minz, maxz))
    if minx > maxx or miny > maxy:
        issues.append(Issue("error", "axis_inverted", "Min values must be less than or equal to max values."))
        return _report(parsed, numbers, issues, crosses=False, normalized=[])
    width = maxx - minx
    height = maxy - miny
    if width == 0 or height == 0:
        issues.append(Issue("warning", "degenerate", "The bbox has zero width or zero height."))
    return _report(
        parsed,
        numbers,
        issues,
        crosses=False,
        normalized=[[minx, miny, maxx, maxy]],
        width=width,
        height=height,
        vertical_span=None if minz is None or maxz is None else maxz - minz,
    )


def _looks_swapped(minx: float, miny: float, maxx: float, maxy: float) -> bool:
    latitudes_look_like_longitudes = abs(miny) > 90 and abs(maxy) > 90
    longitudes_look_like_latitudes = abs(minx) <= 90 and abs(maxx) <= 90
    if not (latitudes_look_like_longitudes and longitudes_look_like_latitudes):
        return False
    swapped_south, swapped_north = minx, maxx
    swapped_west, swapped_east = miny, maxy
    if swapped_south > swapped_north:
        return False
    if abs(swapped_south) > 90 or abs(swapped_north) > 90:
        return False
    return abs(swapped_west) <= 180 and abs(swapped_east) <= 180


def _vertical_issues(minz: float | None, maxz: float | None) -> list[Issue]:
    if minz is None or maxz is None:
        return []
    if minz > maxz:
        return [Issue("error", "vertical_inverted", "Minimum height must be less than or equal to maximum height.")]
    return []


def _unpack(
    numbers: list[float],
) -> tuple[float, float, float, float, float | None, float | None]:
    if len(numbers) == 4:
        return numbers[0], numbers[1], numbers[2], numbers[3], None, None
    return numbers[0], numbers[1], numbers[3], numbers[4], numbers[2], numbers[5]


def _report(
    parsed: CrsInfo,
    numbers: list[float] | None,
    issues: list[Issue],
    *,
    crosses: bool,
    normalized: list[list[float]],
    width: float | None = None,
    height: float | None = None,
    vertical_span: float | None = None,
) -> dict[str, Any]:
    dimension: int | None
    if numbers is None:
        dimension = None
    elif len(numbers) == 6:
        dimension = 3
    else:
        dimension = 2
    valid = not any(issue.severity == "error" for issue in issues)
    return {
        "valid": valid,
        "crs": parsed.as_dict(),
        "dimension": dimension,
        "bbox": numbers,
        "width": width,
        "height": height,
        "vertical_span": vertical_span,
        "unit": parsed.unit,
        "crosses_antimeridian": crosses if valid else False,
        "normalized": normalized if valid else [],
        "issues": [issue.as_dict() for issue in issues],
    }
