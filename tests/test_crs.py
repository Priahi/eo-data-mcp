"""CRS parsing."""

from __future__ import annotations

import pytest

from eo_data_mcp.crs import parse_crs


@pytest.mark.parametrize(
    "value",
    [
        "EPSG:4326",
        "epsg:4326",
        "  EPSG:4326  ",
        "EPSG::4326",
        "urn:ogc:def:crs:EPSG::4326",
        "http://www.opengis.net/def/crs/EPSG/0/4326",
        "https://www.opengis.net/def/crs/EPSG/0/4326",
    ],
)
def test_epsg_4326_forms(value: str) -> None:
    parsed = parse_crs(value)
    assert parsed.valid is True
    assert parsed.known is True
    assert parsed.authority == "EPSG"
    assert parsed.code == "4326"
    assert parsed.crs_type == "geographic"
    assert parsed.unit == "degree"
    assert parsed.epsg_axis_order == ("lat", "lon")
    assert parsed.stac_axis_order == ("lon", "lat")
    assert any(issue.code == "epsg_geographic_axis_order" for issue in parsed.issues)


def test_crs84_url_is_longitude_latitude() -> None:
    parsed = parse_crs("http://www.opengis.net/def/crs/OGC/1.3/CRS84")
    assert parsed.code == "CRS84"
    assert parsed.epsg_axis_order == ("lon", "lat")
    assert parsed.stac_axis_order == ("lon", "lat")
    assert parsed.issues == ()


def test_crs84h_has_height() -> None:
    parsed = parse_crs("CRS84h")
    assert parsed.code == "CRS84h"
    assert parsed.crs_type == "geographic_3d"
    assert parsed.epsg_axis_order == ("lon", "lat", "h")


def test_utm_north_and_south() -> None:
    north = parse_crs("EPSG:32610")
    south = parse_crs("EPSG:32701")
    assert north.zone == 10 and north.hemisphere == "N" and north.unit == "metre"
    assert south.zone == 1 and south.hemisphere == "S"
    assert "UTM zone 10N" in (north.name or "")
    assert "UTM zone 1S" in (south.name or "")


def test_web_mercator_and_geocentric() -> None:
    mercator = parse_crs("EPSG:3857")
    geocentric = parse_crs("EPSG:4978")
    assert mercator.crs_type == "projected" and mercator.unit == "metre"
    assert geocentric.crs_type == "geocentric" and geocentric.unit == "metre"
    assert geocentric.epsg_axis_order == ("X", "Y", "Z")


def test_unknown_code_is_not_invented() -> None:
    parsed = parse_crs("EPSG:999999")
    assert parsed.valid is True
    assert parsed.known is False
    assert parsed.unit is None
    assert parsed.epsg_axis_order is None
    assert parsed.crs_type is None
    assert any(issue.code == "unknown_crs" for issue in parsed.issues)


@pytest.mark.parametrize("value", ["", "EPSG:", "EPSG:abc", "EPSG:04326", "EPSG:0", "not-a-crs"])
def test_malformed_crs(value: str) -> None:
    parsed = parse_crs(value)
    assert parsed.valid is False
    assert parsed.known is False
    assert parsed.unit is None
    assert any(issue.code == "malformed_crs" for issue in parsed.issues)


def test_unsupported_authority() -> None:
    parsed = parse_crs("urn:ogc:def:crs:IAU::49900")
    assert parsed.valid is False
    assert any(issue.code == "unsupported_authority" for issue in parsed.issues)
