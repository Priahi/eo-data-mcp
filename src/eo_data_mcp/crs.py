"""Parse CRS identifiers against a documented well-known set.

Axis order follows the EPSG registry and the OGC CRS84 definition.
STAC and GeoJSON positions are longitude then latitude. This module reports
both orders and never rewrites a caller's coordinates.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

from eo_data_mcp.support import assert_never

CrsType = Literal["geographic", "geographic_3d", "projected", "geocentric"]
Unit = Literal["degree", "metre"]

_URN = re.compile(
    r"^urn:ogc:def:crs:([A-Za-z0-9]+):([A-Za-z0-9.]*):([A-Za-z0-9]+)$",
    re.IGNORECASE,
)
_URL = re.compile(
    r"^https?://www\.opengis\.net/def/crs/([A-Za-z0-9]+)/([A-Za-z0-9.]+)/([A-Za-z0-9]+)/?$",
    re.IGNORECASE,
)
_SHORT = re.compile(r"^(EPSG|OGC)\s*:\s*:?\s*([A-Za-z0-9]+)$", re.IGNORECASE)
_CRS84 = re.compile(r"^CRS84H?$", re.IGNORECASE)

# Geographic EPSG codes whose registry axis order is latitude, longitude.
_GEODETIC_2D: dict[str, str] = {
    "4326": "WGS 84",
    "4269": "NAD83",
    "4258": "ETRS89",
    "4267": "NAD27",
}
_GEODETIC_3D: dict[str, str] = {
    "4979": "WGS 84 (3D)",
}
_GEOCENTRIC: dict[str, str] = {
    "4978": "WGS 84 (geocentric)",
}
_PROJECTED: dict[str, str] = {
    "3857": "WGS 84 / Pseudo-Mercator",
    "3395": "WGS 84 / World Mercator",
    "2154": "RGF93 v1 / Lambert-93",
    "27700": "OSGB36 / British National Grid",
    "25832": "ETRS89 / UTM zone 32N",
    "3035": "ETRS89-extended / LAEA Europe",
    "5070": "NAD83 / Conus Albers",
    "6933": "WGS 84 / NSIDC EASE-Grid 2.0 Global",
    "4087": "WGS 84 / World Equidistant Cylindrical",
}

_AXIS_WARNING = (
    "EPSG geographic axis order is latitude then longitude. "
    "STAC, GeoJSON and this server use longitude then latitude."
)


@dataclass(frozen=True)
class Issue:
    severity: Literal["error", "warning"]
    code: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return {"severity": self.severity, "code": self.code, "message": self.message}


@dataclass(frozen=True)
class CrsInfo:
    valid: bool
    input: str
    authority: str | None
    code: str | None
    name: str | None
    crs_type: CrsType | None
    unit: Unit | None
    epsg_axis_order: tuple[str, ...] | None
    stac_axis_order: tuple[str, ...] | None
    known: bool
    zone: int | None = None
    hemisphere: Literal["N", "S"] | None = None
    issues: tuple[Issue, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "input": self.input,
            "authority": self.authority,
            "code": self.code,
            "name": self.name,
            "crs_type": self.crs_type,
            "unit": self.unit,
            "epsg_axis_order": list(self.epsg_axis_order) if self.epsg_axis_order else None,
            "stac_axis_order": list(self.stac_axis_order) if self.stac_axis_order else None,
            "known": self.known,
            "zone": self.zone,
            "hemisphere": self.hemisphere,
            "issues": [issue.as_dict() for issue in self.issues],
        }


def parse_crs(value: str) -> CrsInfo:
    """Parse one CRS reference. ``valid`` means the identifier is well formed."""
    text = value.strip()
    parsed = _split(text)
    if parsed is None:
        return _invalid(text, "malformed_crs", "CRS identifier is not a supported EPSG or OGC form.")
    authority, code = parsed
    if authority not in {"EPSG", "OGC"}:
        return _invalid(
            text,
            "unsupported_authority",
            f"Authority {authority} is outside the EPSG and OGC forms this server checks.",
        )
    if authority == "OGC":
        return _ogc(text, code)
    return _epsg(text, code)


def _split(text: str) -> tuple[str, str] | None:
    if not text:
        return None
    crs84 = _CRS84.match(text)
    if crs84:
        return "OGC", text.upper()
    short = _SHORT.match(text)
    if short:
        return short.group(1).upper(), short.group(2)
    urn = _URN.match(text)
    if urn:
        return urn.group(1).upper(), urn.group(3)
    url = _URL.match(text)
    if url:
        return url.group(1).upper(), url.group(3)
    return None


def _ogc(text: str, code: str) -> CrsInfo:
    normalized = code.upper()
    if normalized == "CRS84":
        return _known(
            text,
            authority="OGC",
            code="CRS84",
            name="WGS 84 longitude-latitude",
            crs_type="geographic",
            unit="degree",
            epsg_axis_order=("lon", "lat"),
            stac_axis_order=("lon", "lat"),
            issues=(),
        )
    if normalized == "CRS84H":
        return _known(
            text,
            authority="OGC",
            code="CRS84h",
            name="WGS 84 longitude-latitude-height",
            crs_type="geographic_3d",
            unit="degree",
            epsg_axis_order=("lon", "lat", "h"),
            stac_axis_order=("lon", "lat", "h"),
            issues=(),
        )
    return _unknown(text, "OGC", normalized)


def _epsg(text: str, code: str) -> CrsInfo:
    if not code.isdigit() or code.startswith("0"):
        return _invalid(text, "malformed_crs", "EPSG code must be a positive integer without leading zeros.")
    number = int(code)
    if number < 1 or number > 1_000_000:
        return _invalid(text, "malformed_crs", "EPSG code is outside the range 1 to 1000000.")
    if code in _GEODETIC_2D:
        return _geographic(text, code, _GEODETIC_2D[code], "geographic", ("lat", "lon"), ("lon", "lat"))
    if code in _GEODETIC_3D:
        return _geographic(
            text,
            code,
            _GEODETIC_3D[code],
            "geographic_3d",
            ("lat", "lon", "h"),
            ("lon", "lat", "h"),
        )
    if code in _GEOCENTRIC:
        return _known(
            text,
            authority="EPSG",
            code=code,
            name=_GEOCENTRIC[code],
            crs_type="geocentric",
            unit="metre",
            epsg_axis_order=("X", "Y", "Z"),
            stac_axis_order=("X", "Y", "Z"),
            issues=(),
        )
    if code in _PROJECTED:
        return _projected(text, code, _PROJECTED[code], zone=None, hemisphere=None)
    utm = _utm(code)
    if utm is not None:
        zone, hemisphere = utm
        name = f"WGS 84 / UTM zone {zone}{hemisphere}"
        return _projected(text, code, name, zone=zone, hemisphere=hemisphere)
    return _unknown(text, "EPSG", code)


def _geographic(
    text: str,
    code: str,
    name: str,
    crs_type: CrsType,
    epsg_axis_order: tuple[str, ...],
    stac_axis_order: tuple[str, ...],
) -> CrsInfo:
    if crs_type not in {"geographic", "geographic_3d"}:
        assert_never(crs_type)  # type: ignore[arg-type]
    return _known(
        text,
        authority="EPSG",
        code=code,
        name=name,
        crs_type=crs_type,
        unit="degree",
        epsg_axis_order=epsg_axis_order,
        stac_axis_order=stac_axis_order,
        issues=(Issue("warning", "epsg_geographic_axis_order", _AXIS_WARNING),),
    )


def _projected(
    text: str,
    code: str,
    name: str,
    *,
    zone: int | None,
    hemisphere: Literal["N", "S"] | None,
) -> CrsInfo:
    return _known(
        text,
        authority="EPSG",
        code=code,
        name=name,
        crs_type="projected",
        unit="metre",
        epsg_axis_order=("easting", "northing"),
        stac_axis_order=("easting", "northing"),
        issues=(),
        zone=zone,
        hemisphere=hemisphere,
    )


def _utm(code: str) -> tuple[int, Literal["N", "S"]] | None:
    number = int(code)
    if 32601 <= number <= 32660:
        return number - 32600, "N"
    if 32701 <= number <= 32760:
        return number - 32700, "S"
    return None


def _known(
    text: str,
    *,
    authority: str,
    code: str,
    name: str,
    crs_type: CrsType,
    unit: Unit,
    epsg_axis_order: tuple[str, ...],
    stac_axis_order: tuple[str, ...],
    issues: tuple[Issue, ...],
    zone: int | None = None,
    hemisphere: Literal["N", "S"] | None = None,
) -> CrsInfo:
    return CrsInfo(
        valid=True,
        input=text,
        authority=authority,
        code=code,
        name=name,
        crs_type=crs_type,
        unit=unit,
        epsg_axis_order=epsg_axis_order,
        stac_axis_order=stac_axis_order,
        known=True,
        zone=zone,
        hemisphere=hemisphere,
        issues=issues,
    )


def _unknown(text: str, authority: str, code: str) -> CrsInfo:
    return CrsInfo(
        valid=True,
        input=text,
        authority=authority,
        code=code,
        name=None,
        crs_type=None,
        unit=None,
        epsg_axis_order=None,
        stac_axis_order=None,
        known=False,
        issues=(
            Issue(
                "warning",
                "unknown_crs",
                "Identifier is syntactically valid and is not in the built-in well-known set. "
                "Axis order and units were not inferred.",
            ),
        ),
    )


def _invalid(text: str, code: str, message: str) -> CrsInfo:
    return CrsInfo(
        valid=False,
        input=text,
        authority=None,
        code=None,
        name=None,
        crs_type=None,
        unit=None,
        epsg_axis_order=None,
        stac_axis_order=None,
        known=False,
        issues=(Issue("error", code, message),),
    )
