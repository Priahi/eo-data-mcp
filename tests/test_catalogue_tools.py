"""Licence, provenance, search and window behaviour on the demo catalogue."""

from __future__ import annotations

from pathlib import Path

import pytest

from eo_data_mcp.assets import band_info, estimated_asset_bytes
from eo_data_mcp.bbox import validate_bbox
from eo_data_mcp.config import ServerConfig
from eo_data_mcp.context import build_context
from eo_data_mcp.errors import ToolError
from eo_data_mcp.fixtures import demo_catalog
from eo_data_mcp.licence import describe_licence_documents, normalize_spdx
from eo_data_mcp.provenance import provenance_from_documents
from eo_data_mcp.stac import LocalCatalog, build_search_url, open_catalog
from eo_data_mcp.temporal import parse_interval
from eo_data_mcp.tools import invoke
from eo_data_mcp.window import plan_window


def test_mixed_band_types_use_the_widest_sample() -> None:
    asset = {
        "proj:shape": [10, 10],
        "eo:bands": [{"data_type": "uint8"}, {"data_type": "float32"}],
    }
    assert band_info(asset) == (2, 4, "float32")
    assert estimated_asset_bytes(asset) == 800


def test_local_catalog_refuses_a_symlink_outside_the_root(tmp_path: Path) -> None:
    root = tmp_path / "catalog"
    collections = root / "collections"
    collections.mkdir(parents=True)
    (root / "catalog.json").write_text('{"type": "Catalog"}', encoding="utf-8")
    outside = tmp_path / "secret.json"
    outside.write_text('{"id": "secret"}', encoding="utf-8")
    (collections / "escape.json").symlink_to(outside)
    with pytest.raises(ToolError) as exc:
        LocalCatalog.load(root)
    assert exc.value.code == "invalid_catalog"
    assert "secret" not in exc.value.message


def test_spdx_normalisation() -> None:
    assert normalize_spdx("cc-by-4.0") == "CC-BY-4.0"
    assert normalize_spdx("https://creativecommons.org/licenses/by/4.0/") == "CC-BY-4.0"
    assert normalize_spdx("https://creativecommons.org/publicdomain/zero/1.0") == "CC0-1.0"
    assert normalize_spdx("proprietary") is None
    assert normalize_spdx("various") is None
    assert normalize_spdx(None) is None


def test_item_licence_overrides_collection() -> None:
    described = describe_licence_documents(
        {"id": "c", "license": "proprietary", "links": []},
        {"id": "i", "properties": {"license": "MIT"}, "links": []},
    )
    assert described["license"] == "MIT"
    assert described["spdx"] == "MIT"
    assert described["source"] == "item"
    assert described["restrictive"] is False


def test_nc_licence_is_restrictive() -> None:
    described = describe_licence_documents({"id": "c", "license": "CC-BY-NC-4.0"}, None)
    assert described["spdx"] == "CC-BY-NC-4.0"
    assert described["restrictive"] is True
    assert described["present"] is True


def test_missing_licence_is_present_false() -> None:
    described = describe_licence_documents({"id": "c"}, None)
    assert described["present"] is False
    assert described["license"] is None
    assert described["restrictive"] is True


def test_demo_provenance_and_search(catalog_path: Path) -> None:
    catalog = LocalCatalog.load(catalog_path)
    item = catalog.get_item("demo-optical", "item-west")
    record = provenance_from_documents(catalog.get_collection("demo-optical"), item)
    assert record["datetime"] == "2024-06-01T18:30:00Z"
    assert record["platform"] == "demo-sat"
    assert record["processing_level"] == "L2A"
    assert record["eo_cloud_cover"] == 12.5
    assert record["license"] == "CC-BY-4.0"
    assert record["providers"][0]["name"] == "Fixture Surveys"
    assert "https://example.com/scenes/item-west-l1c" in record["derived_from"]

    ctx = build_context(ServerConfig(catalog=str(catalog_path)))
    page = invoke("stac_search", {"limit": 10}, ctx)["result"]
    assert [item["id"] for item in page["items"]] == [
        "item-antimeridian",
        "item-west",
        "item-dem",
        "item-old",
    ]
    dated = invoke(
        "stac_search",
        {"datetime": "2024-06-01T18:30:00Z/2024-06-01T18:30:00Z", "limit": 10},
        ctx,
    )["result"]
    assert [item["id"] for item in dated["items"]] == ["item-west"]
    older = invoke("stac_search", {"datetime": "../2020-01-01T00:00:00Z", "limit": 10}, ctx)["result"]
    assert [item["id"] for item in older["items"]] == ["item-old"]
    swapped = invoke("stac_search", {"bbox": [45.0, -123.5, 46.25, -122.0]}, ctx)
    assert swapped["ok"] is False
    assert swapped["error"]["code"] == "invalid_bbox"


def test_open_interval_parser() -> None:
    start, end = parse_interval("../2020-01-01T00:00:00Z")
    assert start is None and end is not None
    start, end = parse_interval("2024-01-01T00:00:00Z/..")
    assert start is not None and end is None


def test_file_url_catalog(catalog_path: Path) -> None:
    opened = open_catalog(catalog_path.as_uri(), timeout_s=5, max_bytes=1000)
    assert opened.kind == "local"
    assert opened.get_collection("demo-dem")["license"] == "proprietary"


def test_search_url_encodes_filters() -> None:
    url = build_search_url(
        "https://example.com/stac/",
        collections=("demo-optical", "demo-dem"),
        bbox=(-123.5, 45.0, -122.0, 46.25),
        datetime="2024-06-01T00:00:00Z/2024-06-02T00:00:00Z",
        limit=20,
    )
    assert url.startswith("https://example.com/stac/search?")
    assert "collections=demo-optical%2Cdemo-dem" in url
    assert "bbox=-123.5%2C45%2C-122%2C46.25" in url
    assert "limit=20" in url


def test_window_exact_partial_and_full(catalog_path: Path) -> None:
    catalog = LocalCatalog.load(catalog_path)
    asset = catalog.get_item("demo-optical", "item-west")["assets"]["visual"]
    partial = plan_window(
        asset,
        [500300, 5099400, 500600, 5099700],
        "EPSG:32610",
        max_pixels=4_000_000,
        max_bytes=32 * 1024 * 1024,
        max_pixels_requested=None,
        server_max_pixels=4_000_000,
    )
    assert (partial["col_off"], partial["row_off"], partial["width"], partial["height"]) == (10, 10, 10, 10)
    assert partial["fetched"] is False
    full = plan_window(
        asset,
        [500000, 5094000, 512000, 5100000],
        None,
        max_pixels=4_000_000,
        max_bytes=32 * 1024 * 1024,
        max_pixels_requested=None,
        server_max_pixels=4_000_000,
    )
    assert (full["width"], full["height"], full["proj_shape"]) == (400, 200, [200, 400])
    assert full["clipped"] is False


def test_window_subpixel_covers_touched_pixels(catalog_path: Path) -> None:
    asset = LocalCatalog.load(catalog_path).get_item("demo-optical", "item-west")["assets"]["visual"]
    planned = plan_window(
        asset,
        [500015, 5099955, 500045, 5099985],
        "EPSG:32610",
        max_pixels=1000,
        max_bytes=10_000,
        max_pixels_requested=None,
        server_max_pixels=1000,
    )
    assert planned["col_off"] == 0
    assert planned["width"] == 2
    assert planned["fetched"] is False


def test_window_clips_and_rejects_outside_or_rotated(catalog_path: Path) -> None:
    asset = LocalCatalog.load(catalog_path).get_item("demo-optical", "item-west")["assets"]["visual"]
    clipped = plan_window(
        asset,
        [499700, 5099700, 500300, 5100000],
        "EPSG:32610",
        max_pixels=1000,
        max_bytes=10_000,
        max_pixels_requested=None,
        server_max_pixels=1000,
    )
    assert clipped["clipped"] is True
    assert clipped["col_off"] == 0
    assert clipped["width"] == 10
    with pytest.raises(ToolError) as outside:
        plan_window(
            asset,
            [600000, 5094000, 601000, 5100000],
            "EPSG:32610",
            max_pixels=1000,
            max_bytes=10_000,
            max_pixels_requested=None,
            server_max_pixels=1000,
        )
    assert outside.value.code == "window_outside_asset"
    rotated = dict(asset)
    rotated["proj:transform"] = [30, 1, 500000, 0, -30, 5100000, 0, 0, 1]
    with pytest.raises(ToolError) as rotated_error:
        plan_window(
            rotated,
            [500000, 5094000, 500030, 5100000],
            "EPSG:32610",
            max_pixels=1000,
            max_bytes=10_000,
            max_pixels_requested=None,
            server_max_pixels=1000,
        )
    assert rotated_error.value.code == "rotated_transform_unsupported"


def test_window_size_caps_and_crs_mismatch(catalog_path: Path, demo_ctx) -> None:
    asset = LocalCatalog.load(catalog_path).get_item("demo-optical", "item-west")["assets"]["visual"]
    with pytest.raises(ToolError) as bytes_error:
        plan_window(
            asset,
            [500300, 5099400, 500600, 5099700],
            "EPSG:32610",
            max_pixels=1000,
            max_bytes=10,
            max_pixels_requested=None,
            server_max_pixels=1000,
        )
    assert bytes_error.value.code == "window_bytes_exceeded"
    with pytest.raises(ToolError) as mismatch:
        plan_window(
            asset,
            [-123.5, 45.0, -122.0, 46.25],
            "EPSG:4326",
            max_pixels=1000,
            max_bytes=10_000,
            max_pixels_requested=None,
            server_max_pixels=1000,
        )
    assert mismatch.value.code == "crs_mismatch"
    missing = LocalCatalog.load(catalog_path).get_item("demo-optical", "item-west")["assets"]["data"]
    with pytest.raises(ToolError) as missing_crs:
        plan_window(
            missing,
            [0, 0, 1, 1],
            None,
            max_pixels=10,
            max_bytes=10,
            max_pixels_requested=None,
            server_max_pixels=10,
        )
    assert missing_crs.value.code == "missing_asset_crs"

    tight = build_context(ServerConfig(catalog=str(demo_catalog()), max_window_pixels=50))
    refused = invoke(
        "plan_asset_window",
        {
            "collection": "demo-optical",
            "item_id": "item-west",
            "asset": "visual",
            "bbox": [500300, 5099400, 500600, 5099700],
            "bbox_crs": "EPSG:32610",
            "max_pixels": 1000,
        },
        tight,
    )
    assert refused["ok"] is False
    assert refused["error"]["code"] == "window_too_large"
    assert refused["error"]["details"]["max_pixels"] == 50
    assert demo_ctx.catalog is not None
    assert validate_bbox([0, 0, 1, 1])["crs"]["code"] == "CRS84"
