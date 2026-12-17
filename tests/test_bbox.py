"""Bounding box validation."""

from __future__ import annotations

from eo_data_mcp.bbox import footprints, intersects, validate_bbox


def test_normal_geographic_box() -> None:
    report = validate_bbox([-123.5, 45.0, -122.0, 46.25], "OGC:CRS84")
    assert report["valid"] is True
    assert report["crosses_antimeridian"] is False
    assert report["unit"] == "degree"
    assert report["width"] == 1.5
    assert report["height"] == 1.25
    assert report["issues"] == []
    assert report["normalized"] == [[-123.5, 45.0, -122.0, 46.25]]


def test_latitude_over_90() -> None:
    report = validate_bbox([0, 0, 10, 95], "CRS84")
    assert report["valid"] is False
    assert _codes(report) == ["latitude_out_of_range"]


def test_swapped_axes() -> None:
    report = validate_bbox([45.0, -123.5, 46.25, -122.0], "EPSG:4326")
    assert report["valid"] is False
    assert "axis_order_suspect" in _codes(report)
    assert "units_look_like_metres" not in _codes(report)


def test_antimeridian_split() -> None:
    report = validate_bbox([170, -10, -170, 5], "OGC:CRS84")
    assert report["valid"] is True
    assert report["crosses_antimeridian"] is True
    assert report["width"] == 20
    assert report["normalized"] == [[170, -10, 180.0, 5], [-180.0, -10, -170, 5]]
    parts = footprints([170, -10, -170, 5])
    assert len(parts) == 2
    assert intersects(parts[0], (175, -8, 176, 2)) is True
    assert intersects(parts[0], (0, 0, 1, 1)) is False


def test_metres_rejected_as_degrees_and_accepted_as_utm() -> None:
    metres = [500000, 4970000, 510000, 4980000]
    as_degrees = validate_bbox(metres, "EPSG:4326")
    as_utm = validate_bbox(metres, "EPSG:32610")
    assert as_degrees["valid"] is False
    assert "units_look_like_metres" in _codes(as_degrees)
    assert as_utm["valid"] is True
    assert as_utm["unit"] == "metre"
    assert as_utm["issues"] == []
    assert as_utm["width"] == 10000
    assert as_utm["height"] == 10000


def test_inverted_latitude_and_projected_axis() -> None:
    geographic = validate_bbox([0, 10, 1, 5], "CRS84")
    projected = validate_bbox([10, 10, 1, 20], "EPSG:3857")
    assert geographic["valid"] is False
    assert "latitude_inverted" in _codes(geographic)
    assert projected["valid"] is False
    assert "axis_inverted" in _codes(projected)


def test_degenerate_and_degree_like_projected_values() -> None:
    degenerate = validate_bbox([0, 0, 0, 1], "CRS84")
    assert degenerate["valid"] is True
    assert "degenerate" in _codes(degenerate)
    small = validate_bbox([-10, -10, 10, 10], "EPSG:32610")
    assert small["valid"] is True
    assert "units_look_like_degrees" in _codes(small)
    assert "utm_easting_unusual" in _codes(small)


def test_three_dimensional_and_inverted_height() -> None:
    box = validate_bbox([-10, -20, 0, 10, 20, 100], "CRS84")
    assert box["valid"] is True
    assert box["dimension"] == 3
    assert box["vertical_span"] == 100
    inverted = validate_bbox([-10, -20, 5, 10, 20, 1], "CRS84")
    assert inverted["valid"] is False
    assert "vertical_inverted" in _codes(inverted)


def test_non_numeric_and_wrong_length() -> None:
    assert "non_numeric" in _codes(validate_bbox([True, 0, 1, 1], "CRS84"))
    assert "non_numeric" in _codes(validate_bbox([float("nan"), 0, 1, 1], "CRS84"))
    assert "wrong_length" in _codes(validate_bbox([0, 0, 1], "CRS84"))
    assert "wrong_length" in _codes(validate_bbox("0,0,1,1", "CRS84"))


def test_unknown_crs_does_not_invent_degree_limits() -> None:
    report = validate_bbox([0, 0, 1, 1], "EPSG:999999")
    assert report["valid"] is True
    assert "unknown_crs_bounds_not_checked" in _codes(report)
    assert report["unit"] is None


def test_malformed_crs_fails_the_bbox() -> None:
    report = validate_bbox([0, 0, 1, 1], "nope")
    assert report["valid"] is False
    assert "malformed_crs" in _codes(report)


def _codes(report: dict) -> list[str]:
    return [issue["code"] for issue in report["issues"]]
