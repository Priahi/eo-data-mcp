"""STAC asset metadata used by inspection and window planning."""

from __future__ import annotations

from typing import Any

_DTYPE_BYTES = {
    "uint8": 1,
    "int8": 1,
    "uint16": 2,
    "int16": 2,
    "uint32": 4,
    "int32": 4,
    "float32": 4,
    "uint64": 8,
    "int64": 8,
    "float64": 8,
}
_SATURATION = 10**15


def band_info(asset: dict[str, Any]) -> tuple[int, int, str | None]:
    """Return ``(band_count, bytes_per_sample, data_type)``."""
    bands = asset.get("eo:bands")
    if not isinstance(bands, list) or not bands:
        bands = asset.get("raster:bands")
    if not isinstance(bands, list) or not bands:
        return 1, 1, None
    data_type: str | None = None
    for band in bands:
        if isinstance(band, dict) and isinstance(band.get("data_type"), str):
            data_type = band["data_type"]
            break
    sample_bytes = _DTYPE_BYTES.get(data_type.lower(), 1) if data_type else 1
    return len(bands), sample_bytes, data_type


def estimated_asset_bytes(asset: dict[str, Any]) -> int | None:
    """Byte estimate from ``proj:shape`` and band data type, if both exist."""
    shape = asset.get("proj:shape")
    if not isinstance(shape, list) or len(shape) != 2:
        return None
    rows, cols = shape
    if not _positive_int(rows) or not _positive_int(cols):
        return None
    band_count, sample_bytes, _data_type = band_info(asset)
    return saturate(int(rows), int(cols), band_count, sample_bytes)


def asset_summary(key: str, asset: dict[str, Any], *, max_bytes: int) -> dict[str, Any]:
    """Compact asset record. Does not fetch ``href``."""
    band_count, sample_bytes, data_type = band_info(asset)
    estimated = estimated_asset_bytes(asset)
    shape = asset.get("proj:shape") if isinstance(asset.get("proj:shape"), list) else None
    return {
        "key": key,
        "href": asset.get("href") if isinstance(asset.get("href"), str) else None,
        "type": asset.get("type") if isinstance(asset.get("type"), str) else None,
        "title": asset.get("title") if isinstance(asset.get("title"), str) else None,
        "roles": _strings(asset.get("roles")),
        "proj_epsg": asset.get("proj:epsg") if _positive_int(asset.get("proj:epsg")) else None,
        "proj_shape": shape,
        "proj_transform": asset.get("proj:transform") if isinstance(asset.get("proj:transform"), list) else None,
        "proj_bbox": asset.get("proj:bbox") if isinstance(asset.get("proj:bbox"), list) else None,
        "band_count": band_count,
        "bytes_per_sample": sample_bytes,
        "data_type": data_type,
        "estimated_bytes": estimated,
        "exceeds_byte_cap": estimated is not None and estimated > max_bytes,
    }


def asset_crs_identifier(asset: dict[str, Any]) -> str | None:
    """Return ``proj:epsg`` or ``proj:code`` as a CRS string."""
    epsg = asset.get("proj:epsg")
    if _positive_int(epsg):
        return f"EPSG:{int(epsg)}"
    code = asset.get("proj:code")
    if isinstance(code, str) and code.strip():
        return code.strip()
    return None


def saturate(*parts: int) -> int:
    """Multiply positive integers, capping the product so it cannot overflow."""
    total = 1
    for part in parts:
        if part < 1:
            return 0
        if total > _SATURATION // part:
            return _SATURATION
        total *= part
    return total


def _positive_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _strings(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]
