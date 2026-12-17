"""Pixel-window planning for a north-up STAC projection transform.

``proj:shape`` is ``[rows, cols]``. This module does not read raster bytes.
``fetched`` is always false. A window larger than the configured cap is refused
before any read could happen.
"""

from __future__ import annotations

import math
from typing import Any

from eo_data_mcp.assets import asset_crs_identifier, band_info, saturate
from eo_data_mcp.bbox import validate_bbox
from eo_data_mcp.crs import parse_crs
from eo_data_mcp.errors import ToolError
from eo_data_mcp.support import is_positive_int


def plan_window(
    asset: dict[str, Any],
    bbox: list[float],
    bbox_crs: str | None,
    *,
    max_pixels: int,
    max_bytes: int,
    max_pixels_requested: int | None,
    server_max_pixels: int,
) -> dict[str, Any]:
    """Map ``bbox`` into a pixel window in the asset CRS and enforce size caps."""
    crs_id = asset_crs_identifier(asset)
    if crs_id is None:
        raise ToolError("missing_asset_crs", "Asset has no proj:epsg or proj:code.")
    asset_crs = parse_crs(crs_id)
    if not asset_crs.valid or not asset_crs.known:
        raise ToolError(
            "missing_asset_crs",
            "Asset CRS is not in the built-in well-known set, so the window was not planned.",
            {"crs": crs_id},
        )
    requested_crs = bbox_crs or crs_id
    query_crs = parse_crs(requested_crs)
    if not query_crs.valid or not query_crs.known:
        raise ToolError("invalid_crs", "bbox_crs is not a known CRS.", {"crs": requested_crs})
    if not _same_crs(asset_crs.authority, asset_crs.code, query_crs.authority, query_crs.code):
        raise ToolError(
            "crs_mismatch",
            "bbox_crs does not match the asset CRS. This server does not reproject windows.",
            {"asset_crs": f"{asset_crs.authority}:{asset_crs.code}", "bbox_crs": requested_crs},
        )
    report = validate_bbox(bbox, requested_crs)
    if report["valid"] is not True:
        raise ToolError("invalid_bbox", "bbox is not valid in the asset CRS.", {"issues": report["issues"]})

    affine = _affine(asset.get("proj:transform"))
    rows, cols = _shape(asset.get("proj:shape"))
    minx, miny, maxx, maxy = _horizontal(bbox)
    raw_col0, raw_col1 = _span(minx, maxx, affine[0], affine[2])
    raw_row0, raw_row1 = _span(miny, maxy, affine[4], affine[5])
    col0 = _clip(raw_col0, cols)
    col1 = _clip(raw_col1, cols)
    row0 = _clip(raw_row0, rows)
    row1 = _clip(raw_row1, rows)
    width = col1 - col0
    height = row1 - row0
    if width <= 0 or height <= 0:
        raise ToolError("window_outside_asset", "The bbox does not cover any pixel of the asset.")
    pixel_count = width * height
    band_count, sample_bytes, _data_type = band_info(asset)
    estimated = saturate(pixel_count, band_count, sample_bytes)
    details = {
        "pixel_count": pixel_count,
        "max_pixels": max_pixels,
        "estimated_bytes": estimated,
        "max_bytes": max_bytes,
        "width": width,
        "height": height,
    }
    if pixel_count > max_pixels:
        raise ToolError(
            "window_too_large",
            f"Window is {pixel_count} pixels, above the cap of {max_pixels}.",
            details,
        )
    if estimated > max_bytes:
        raise ToolError(
            "window_bytes_exceeded",
            f"Window is about {estimated} bytes, above the cap of {max_bytes}.",
            details,
        )
    clipped = (col0, col1, row0, row1) != (raw_col0, raw_col1, raw_row0, raw_row1)
    return {
        "bbox_crs": f"{query_crs.authority}:{query_crs.code}",
        "asset_crs": f"{asset_crs.authority}:{asset_crs.code}",
        "col_off": col0,
        "row_off": row0,
        "width": width,
        "height": height,
        "pixel_count": pixel_count,
        "band_count": band_count,
        "bytes_per_sample": sample_bytes,
        "estimated_bytes": estimated,
        "clipped": clipped,
        "proj_shape": [rows, cols],
        "max_pixels_requested": max_pixels_requested,
        "max_pixels_applied": max_pixels,
        "server_max_pixels": server_max_pixels,
        "fetched": False,
    }


def _same_crs(
    left_auth: str | None,
    left_code: str | None,
    right_auth: str | None,
    right_code: str | None,
) -> bool:
    if left_auth is None or left_code is None or right_auth is None or right_code is None:
        return False
    return left_auth.upper() == right_auth.upper() and left_code.upper() == right_code.upper()


def _affine(transform: object) -> tuple[float, float, float, float, float, float]:
    if not isinstance(transform, list) or len(transform) not in {6, 9}:
        raise ToolError("missing_proj_transform", "proj:transform must be a 6 or 9 number affine.")
    numbers: list[float] = []
    for value in transform[:6]:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise ToolError("missing_proj_transform", "proj:transform values must be finite numbers.")
        numbers.append(float(value))
    a, b, c, d, e, f = numbers
    if abs(b) > 1e-9 or abs(d) > 1e-9:
        raise ToolError(
            "rotated_transform_unsupported",
            "Only a north-up transform (zero rotation terms) can be planned.",
        )
    if a == 0 or e == 0:
        raise ToolError("missing_proj_transform", "proj:transform scale is zero.")
    return a, b, c, d, e, f


def _shape(shape: object) -> tuple[int, int]:
    if not isinstance(shape, list) or len(shape) != 2:
        raise ToolError("missing_proj_shape", "proj:shape must be [rows, cols].")
    rows, cols = shape
    if not is_positive_int(rows) or not is_positive_int(cols):
        raise ToolError("missing_proj_shape", "proj:shape must be positive integers [rows, cols].")
    return int(rows), int(cols)


def _horizontal(bbox: list[float]) -> tuple[float, float, float, float]:
    if len(bbox) == 6:
        return float(bbox[0]), float(bbox[1]), float(bbox[3]), float(bbox[4])
    return float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])


def _span(first: float, second: float, scale: float, origin: float) -> tuple[int, int]:
    start = _snap((first - origin) / scale)
    end = _snap((second - origin) / scale)
    low, high = sorted((start, end))
    return math.floor(low + 1e-9), math.ceil(high - 1e-9)


def _snap(value: float) -> float:
    nearest = round(value)
    if abs(value - nearest) <= 1e-6:
        return float(nearest)
    return value


def _clip(value: int, limit: int) -> int:
    return max(0, min(limit, value))

