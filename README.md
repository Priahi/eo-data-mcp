# eo-data-mcp

Agents that search satellite catalogues mix up longitude and latitude, treat metres as degrees, and plan reads larger than they can fetch. `eo-data-mcp` is an MCP server that searches a [STAC](https://github.com/radiantearth/stac-spec) catalogue, checks those coordinates, and plans a pixel window without downloading imagery.

`geo-mcp-conformance` runs a fixed suite against this server, or against another server that exposes the same tools. The package includes a synthetic catalogue, so the tools and the suite run with no account and no network.

The package has no runtime dependencies. Python 3.11, 3.12, or 3.13. Apache-2.0. Author: Parsa Riahi, Toronto. Write-ups: [parsariahi.com](https://parsariahi.com). Source: [github.com/Priahi/eo-data-mcp](https://github.com/Priahi/eo-data-mcp).

## Install

```bash
pip install eo-data-mcp
```

From a checkout, including the test tools:

```bash
pip install -e ".[dev]"
```

## Quick start

Serve the synthetic catalogue:

```bash
eo-data-mcp serve --demo
```

Call one tool without an MCP client:

```bash
eo-data-mcp call validate_crs --json '{"crs": "EPSG:4326"}'
```

`EPSG:4326` is geographic degrees. The EPSG registry orders that CRS as latitude, then longitude. Search boxes in this server stay longitude, then latitude, which is the STAC and GeoJSON order.

Run the core suite:

```bash
geo-mcp-conformance run --server "eo-data-mcp serve --demo" --suite core
geo-mcp-conformance run --in-process --suite core --format json
```

The process exits 0 when every check passes and 1 when any check fails. A bad flag exits 2.

`python -m eo_data_mcp` and `python -m geo_mcp_conformance` call the same entry points.

## MCP clients

The server reads JSON-RPC from stdin and writes one JSON object per line to stdout. `--verbose` logs a ready line on stderr. Content-Length frames are accepted on input. Supported protocol versions are `2024-11-05`, `2025-03-26`, and `2025-06-18`.

### Claude Desktop

Add this to `claude_desktop_config.json` (`~/Library/Application Support/Claude/` on macOS, `%APPDATA%\Claude\` on Windows, `~/.config/Claude/` on Linux):

```json
{
  "mcpServers": {
    "eo-data": {
      "command": "eo-data-mcp",
      "args": ["serve", "--demo"]
    }
  }
}
```

### Cursor

The same JSON goes in `~/.cursor/mcp.json`, or in `.cursor/mcp.json` inside a project:

```json
{
  "mcpServers": {
    "eo-data": {
      "command": "eo-data-mcp",
      "args": ["serve", "--demo"]
    }
  }
}
```

### MCP Inspector

```bash
npx @modelcontextprotocol/inspector eo-data-mcp serve --demo
```

Replace the demo args with a remote catalogue when you want live STAC:

```json
"args": ["serve", "--catalog", "https://earth-search.aws.element84.com/v1"]
```

## Tools

| Tool | What it returns |
|---|---|
| `stac_list_collections` | Collection id, title, spatial and temporal extent, and the STAC `license` field |
| `stac_search` | One page of items matching a longitude/latitude bbox, a STAC datetime interval, and collection ids. `next` is the following page URL when the API sends one |
| `stac_get_item` | One item: geometry (bounded), a property subset, asset summaries, and links |
| `stac_inspect_asset` | Media type, roles, href, `proj:shape`, transform, band count, and an estimated size |
| `validate_crs` | Authority, code, type, unit, EPSG axis order, and the STAC axis order |
| `validate_bbox` | Range, axis order, units, antimeridian split, and degenerate boxes |
| `describe_licence` | The STAC `license` string, an SPDX id when one is known, and a restrictive flag |
| `item_provenance` | Datetime, platform, processing level, providers, licence, and `derived_from` links |
| `plan_asset_window` | Pixel window from `proj:transform` and `proj:shape`. `fetched` is false |
| `server_limits` | The active caps. This call does not read the catalogue |

`plan_asset_window` sizes a read. It refuses a window that would exceed the pixel cap or the byte cap. `proj:shape` is `[rows, cols]`. A rotated transform is refused. A bbox CRS that differs from the asset CRS is refused. The byte estimate uses `proj:shape` and the widest declared band type. It is not the size of the file on disk.

Search boxes are longitude, latitude on CRS84. A swapped pair, or a metre box sent as degrees, is an error.

## Earth Search example

[Earth Search](https://earth-search.aws.element84.com/v1) publishes Sentinel-2 Level-2A as the collection `sentinel-2-l2a`. This command searches a box around Toronto for 1 July 2024 through 15 July 2024:

```bash
eo-data-mcp call stac_search \
  --catalog https://earth-search.aws.element84.com/v1 \
  --json '{"collections":["sentinel-2-l2a"],"bbox":[-79.55,43.58,-79.25,43.75],"datetime":"2024-07-01T00:00:00Z/2024-07-15T00:00:00Z","limit":2}'
```

The bbox is `[west, south, east, north]`. For that closed interval the API includes the scene `S2A_17TPJ_20240714_0_L2A` (`2024-07-14T16:21:13.980000Z`). `limit` 2 asks for two scenes. When more scenes match, `truncated` is true and `next` is an absolute URL for the following page. This server does not request `next`.

Inspect one returned asset, still without downloading it:

```bash
eo-data-mcp call stac_inspect_asset \
  --catalog https://earth-search.aws.element84.com/v1 \
  --json '{"collection":"sentinel-2-l2a","item_id":"S2A_17TPJ_20240714_0_L2A","asset":"visual"}'
```

Read the terms of the catalogue you point `--catalog` at. Earth Search is a public STAC API. Other APIs can require an account this server does not send.

## Limits

Defaults apply to every `serve` and `call` process. Flags override environment variables.

| Cap | Default | Flag | Environment variable |
|---|---|---|---|
| Items in one search | 20 | `--max-items` | `EO_DATA_MCP_MAX_ITEMS` |
| STAC response body | 32 MiB | `--max-bytes` | `EO_DATA_MCP_MAX_BYTES` |
| Planned window | 4,000,000 pixels | `--max-window-pixels` | `EO_DATA_MCP_MAX_WINDOW_PIXELS` |
| Catalogue reads | 60 per 60 seconds | `--rate-limit` | `EO_DATA_MCP_RATE_LIMIT` |
| HTTP timeout | 30 seconds | `--timeout` | `EO_DATA_MCP_TIMEOUT` |

`validate_crs`, `validate_bbox`, and `server_limits` do not count toward the rate limit. A search or window call that fails argument checks does not count either. A per-call `max_pixels` on `plan_asset_window` can tighten the server cap and cannot raise it. The core suite requires a search `limit` of one billion to come back with `limit_applied` at or below 100.

The catalogue is `--catalog`, `--demo`, or `EO_DATA_MCP_CATALOG`. `--demo` and `--catalog` together are an error.

## Results

Tool results use one envelope:

```json
{"ok": true, "result": {}}
```

```json
{"ok": false, "error": {"code": "window_too_large", "message": "..."}}
```

A safety refusal is a normal tool result (`isError` false) so the caller can read the code. `unknown_tool` and `invalid_arguments` are protocol errors (`isError` true) and still use the same envelope.

| Code | When |
|---|---|
| `timeout` | The HTTP call exceeded `--timeout`, or the API returned 408 or 504 |
| `network_error` | DNS, connection, or a closed socket |
| `upstream_rate_limited` | The API returned HTTP 429. `retry_after` is the `Retry-After` header when one was sent |
| `rate_limited` | This process hit its own catalogue-read cap. `retry_after_s` is how long to wait |
| `http_error` | Another HTTP status, or a URL that is not http(s) or that contains a password |
| `response_too_large` | The STAC body exceeded the byte cap |
| `invalid_bbox` | The search box is not longitude, latitude in range |
| `window_too_large` | The planned window has more pixels than the cap |
| `window_bytes_exceeded` | The planned window's estimated bytes exceed the cap |

## Conformance

`geo-mcp-conformance` starts a server, calls `initialize` and `tools/list`, then runs each check. A missing tool fails that check. A transport failure is an error. The scorecard lists both.

```bash
geo-mcp-conformance list-checks --suite core
geo-mcp-conformance run --server "python -m eo_data_mcp serve --demo" --suite core --format json --output scorecard.json
```

`--tool-map` is a JSON object from the canonical tool name to the name that server exposes. `--in-process` runs the reference server without a subprocess and defaults to the demo catalogue.

### Core checks

The core suite has 20 checks. Extended checks cover the same rules on more cases. `geo-mcp-conformance list-checks --suite all` prints both. `--suite all` runs both.

| Check | Expectation |
|---|---|
| `crs-epsg-4326-lat-lon` | Geographic degrees. EPSG axis order is latitude, longitude. STAC order is longitude, latitude |
| `crs-crs84-lon-lat` | OGC CRS84 is longitude, latitude and has no EPSG axis warning |
| `crs-utm-32610-metres` | EPSG:32610 is UTM zone 10N in metres |
| `crs-rejects-malformed` | `EPSG:` is invalid and is not given a unit |
| `bbox-valid-geographic` | A west/south/east/north box is valid |
| `bbox-rejects-latitude-over-90` | Latitude above 90 is rejected |
| `bbox-flags-swapped-axes` | Latitude values placed in the longitude slots are rejected |
| `bbox-antimeridian-split` | West greater than east, inside [-180, 180], splits into two boxes |
| `bbox-metres-not-degrees` | A metre box is rejected when the CRS is EPSG:4326 |
| `bbox-projected-accepts-metres` | The same numbers are valid in EPSG:32610 |
| `bbox-degenerate-warning` | A zero-width box warns and stays valid |
| `licence-field-present` | The STAC `license` field is a non-empty string |
| `licence-spdx-cc-by-4` | `CC-BY-4.0` maps to that SPDX id and is not marked restrictive |
| `search-lon-lat-bbox-filter` | Search returns longitude/latitude boxes and only the intersecting item |
| `search-datetime-excludes-outside` | A closed datetime interval drops items outside it |
| `search-limit-is-capped` | A request for 1e9 items is capped at or below 100 |
| `provenance-core-fields` | Datetime, platform, licence, bbox, and `derived_from` are kept |
| `asset-inspection` | Media type, roles, href, and `proj:shape` as `[rows, cols]` |
| `window-pixel-bounds` | A 10 by 10 pixel window lands on columns 10 and rows 10, and `fetched` is false |
| `window-oversize-refused` | `max_pixels` below the planned window returns `window_too_large` |

### How to add a check

Add a `Check` to `CHECKS` in `src/geo_mcp_conformance/checks.py`. Set `suite` to `core` or `extended`, name the canonical tool, give JSON arguments, and return `None` from `evaluate` when the envelope passes. Return a short string when it does not. The runner treats that string as the scorecard detail.

The demo catalogue lives in `src/eo_data_mcp/fixtures/stac/`. Items and numbers in the core suite are defined by those files. Keep new fixtures synthetic.

### Pytest plugin

With the package installed, pytest loads `geo_mcp_conformance`. A test can ask for the `conformance_report` fixture:

```python
def test_server(conformance_report):
    assert conformance_report.ok
```

Run it with the server command:

```bash
pytest --mcp-server "eo-data-mcp serve --demo" --mcp-suite core
```

Without `--mcp-server` the fixture skips.

### Scorecard

JSON:

```json
{
  "server": {"name": "eo-data-mcp", "version": "0.1.0"},
  "suite": "core",
  "summary": {"passed": 20, "failed": 0, "errors": 0, "skipped": 0, "total": 20},
  "ok": true,
  "checks": [
    {"id": "crs-epsg-4326-lat-lon", "status": "passed", "detail": "", "tool": "validate_crs"}
  ]
}
```

Markdown is a one-row-per-check table with the same fields. `--format markdown` is the default. `--output` writes the same text to a file.

## Limitations

- The built-in CRS table is a documented subset of EPSG and OGC definitions. Unknown codes stay unknown: no guessed unit and no guessed axis order.
- Search reads one page. `next` is reported and is not fetched. `/collections` is the single document the API returns for that URL.
- Local search intersects item bboxes. It does not test polygon intersection. Remote search sends the bbox to the API and uses that API's intersection rules.
- Window planning accepts a north-up affine (`proj:transform` rotation terms are zero). It does not reproject.
- The server does not download imagery, decode a COG, or sign a cloud URL.
- The server does not send credentials. APIs that require a key are out of scope.
- The rate limit is inside one process. It is not shared across processes.
- Transport is stdio. There is no HTTP or SSE MCP endpoint in this package.
- Tests use the demo catalogue. They do not call a public STAC API.

## Development

```bash
pip install -e ".[dev]"
ruff check
mypy
pytest
python -m eo_data_mcp tools
python -m geo_mcp_conformance run --in-process --suite all --format json
python -m build
twine check dist/*
```

## Specifications

This server follows the public [STAC API](https://github.com/radiantearth/stac-api-spec) item-search parameters and the [Model Context Protocol](https://modelcontextprotocol.io) stdio transport. Licence text in tool results is the STAC `license` field, mapped to an SPDX id only when the value is one this package knows.
