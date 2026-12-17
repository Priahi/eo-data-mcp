"""Rate limit, argument checks and a local STAC API."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from eo_data_mcp.config import ServerConfig
from eo_data_mcp.context import build_context
from eo_data_mcp.fixtures import demo_catalog
from eo_data_mcp.http import HttpClient
from eo_data_mcp.stac import HttpCatalog
from eo_data_mcp.stac import SearchQuery
from eo_data_mcp.tools import invoke


def test_rate_limit_does_not_apply_to_local_geometry() -> None:
    now = {"t": 0.0}

    def clock() -> float:
        return now["t"]

    ctx = build_context(
        ServerConfig(catalog=str(demo_catalog()), rate_limit_count=2, rate_limit_window_s=60),
        clock=clock,
    )
    assert invoke("server_limits", {}, ctx)["ok"] is True
    assert invoke("validate_crs", {"crs": "EPSG:4326"}, ctx)["ok"] is True
    assert invoke("stac_list_collections", {}, ctx)["ok"] is True
    assert invoke("stac_list_collections", {}, ctx)["ok"] is True
    refused = invoke("stac_list_collections", {}, ctx)
    assert refused["ok"] is False
    assert refused["error"]["code"] == "rate_limited"
    assert refused["error"]["details"]["retry_after_s"] == 60
    assert invoke("validate_bbox", {"bbox": [0, 0, 1, 1]}, ctx)["ok"] is True
    now["t"] = 61
    assert invoke("stac_list_collections", {}, ctx)["ok"] is True


def test_unknown_tool_and_unknown_argument(demo_ctx) -> None:
    unknown = invoke("missing", {}, demo_ctx)
    assert unknown["error"]["code"] == "unknown_tool"
    extra = invoke("validate_crs", {"crs": "EPSG:4326", "extra": 1}, demo_ctx)
    assert extra["error"]["code"] == "invalid_arguments"
    assert invoke("stac_get_item", {"collection": "demo-optical", "item_id": "missing"}, demo_ctx)["error"]["code"] == "not_found"
    listed = invoke("stac_list_collections", {}, demo_ctx)["result"]
    assert listed["source"] == "local"
    assert [item["id"] for item in listed["collections"]] == ["demo-dem", "demo-optical"]


def test_remote_stac_api_round_trip() -> None:
    feature = {
        "type": "Feature",
        "id": "remote-1",
        "collection": "demo-optical",
        "bbox": [-1, -1, 1, 1],
        "geometry": None,
        "properties": {"datetime": "2024-01-01T00:00:00Z"},
        "assets": {"visual": {"href": "https://example.com/a.tif", "roles": ["visual"]}},
        "links": [],
    }
    collection = {
        "type": "Collection",
        "id": "demo-optical",
        "title": "Remote",
        "license": "CC0-1.0",
        "extent": {"spatial": {"bbox": [[-1, -1, 1, 1]]}, "temporal": {"interval": [[None, None]]}},
    }

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - stdlib handler name
            parsed = urlparse(self.path)
            if parsed.path == "/search":
                params = parse_qs(parsed.query)
                assert params["collections"] == ["demo-optical"]
                assert params["limit"] == ["2"]
                body = {"type": "FeatureCollection", "features": [feature], "numberMatched": 1, "links": []}
            elif parsed.path == "/collections":
                body = {"collections": [collection], "links": []}
            elif parsed.path == "/collections/demo-optical":
                body = collection
            elif parsed.path == "/collections/demo-optical/items/remote-1":
                body = feature
            else:
                self.send_response(404)
                self.end_headers()
                return
            encoded = json.dumps(body).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, fmt: str, *args: object) -> None:
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    base = f"http://{host}:{port}"
    try:
        catalog = HttpCatalog(base, HttpClient(timeout_s=5, max_bytes=1_000_000))
        page = catalog.search(
            SearchQuery(
                collections=("demo-optical",),
                bbox=None,
                interval=None,
                datetime_text=None,
                limit_requested=2,
                limit_applied=2,
                limit_capped=False,
            )
        )
        assert page["items"][0]["id"] == "remote-1"
        assert page["number_matched"] == 1
        assert catalog.list_collections()[0]["license"] == "CC0-1.0"
        assert catalog.get_item("demo-optical", "remote-1")["id"] == "remote-1"
        tiny = HttpClient(timeout_s=5, max_bytes=20)
        with pytest.raises(Exception) as exc:
            tiny.get_json(base + "/collections")
        assert getattr(exc.value, "code", None) == "response_too_large"
    finally:
        server.shutdown()
