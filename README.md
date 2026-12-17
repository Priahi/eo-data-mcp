# eo-data-mcp

Vendor-neutral Earth observation tools for MCP clients, with a conformance kit that checks CRS, axis order, units, bounding boxes and licence reporting.

| | |
|---|---|
| Reference server | `eo-data-mcp` speaks MCP over stdio and reads a STAC API or a static catalog |
| Conformance | `geo-mcp-conformance` runs a fixed suite and writes a JSON or Markdown scorecard |
| Demo data | A synthetic offline catalogue ships with the package. No account and no network are required |

Write-ups and roadmap: [parsariahi.com](https://parsariahi.com)

## Install

```bash
pip install -e ".[dev]"
```

The package has no runtime dependencies. Python 3.11 or newer is required. The licence is Apache-2.0.

## Quick start

Serve the synthetic catalogue:

```bash
eo-data-mcp serve --demo
```

Point the same server at a STAC API whose terms you have read. The URL below is only a placeholder:

```bash
eo-data-mcp serve --catalog https://example.com/stac/v1
```

Call one tool without an MCP client:

```bash
eo-data-mcp call validate_crs --json '{"crs": "EPSG:4326"}'
```

`EPSG:4326` is reported as geographic degrees. The EPSG registry orders that CRS as latitude then longitude. Search boxes in this server stay longitude then latitude, which is the STAC and GeoJSON order.

Run the core suite against the reference server:

```bash
geo-mcp-conformance run --server "eo-data-mcp serve --demo" --suite core
geo-mcp-conformance run --in-process --suite core --format json
```

The process exits `0` when every check passes and `1` when any check fails.

## Tools

| Tool | What it returns |
|---|---|
| `stac_list_collections` | Collection id, title, spatial and temporal extent, and the STAC `license` field |
| `stac_search` | Items matching a longitude/latitude bbox, a STAC datetime interval, and collection ids |
| `stac_get_item` | One item: geometry (bounded), a property subset, asset summaries, and links |
| `stac_inspect_asset` | Media type, roles, href, `proj:shape`, transform, band count, and an estimated size |
| `validate_crs` | Authority, code, type, unit, EPSG axis order, and the STAC axis order |
| `validate_bbox` | Range, axis order, units, antimeridian split, and degenerate boxes |
| `describe_licence` | The STAC `license` string, an SPDX id when one is known, and a restrictive flag |
| `item_provenance` | Datetime, platform, processing level, providers, licence, and `derived_from` links |
| `plan_asset_window` | Pixel window from `proj:transform` and `proj:shape`. `fetched` is always false |
| `server_limits` | The active caps. This call does not read the catalogue |

`plan_asset_window` sizes a read and refuses one that would exceed the cap. It does not download imagery and it does not decode a COG. `proj:shape` is `[rows, cols]`. Only a north-up affine transform is planned; a rotated transform is refused rather than sampled with the wrong axes. A bbox CRS that differs from the asset CRS is refused rather than reprojected.

Search boxes are always longitude, latitude on CRS84. A swapped pair or a metre box sent as degrees is an error, not an empty result.

## Safety caps

Defaults apply to every `serve` process. Flags override environment variables.

| Cap | Default | Flag | Environment variable |
|---|---|---|---|
| Items in one search | 20 | `--max-items` | `EO_DATA_MCP_MAX_ITEMS` |
| STAC response body | 32 MiB | `--max-bytes` | `EO_DATA_MCP_MAX_BYTES` |
| Planned window | 4,000,000 pixels | `--max-window-pixels` | `EO_DATA_MCP_MAX_WINDOW_PIXELS` |
| Catalogue reads | 60 per 60 seconds | `--rate-limit` | `EO_DATA_MCP_RATE_LIMIT` |
| HTTP timeout | 30 seconds | `--timeout` | `EO_DATA_MCP_TIMEOUT` |

`validate_crs` and `validate_bbox` do not count toward the rate limit. A per-call `max_pixels` on `plan_asset_window` can tighten the server cap and cannot raise it. The core suite requires a search `limit` of one billion to come back with `limit_applied` at or below 100.

Local catalogues are read only from the directory that contains `catalog.json`. Asset hrefs are reported and are not opened.

## MCP clients

The server reads JSON-RPC from stdin and writes one JSON message per line to stdout. Logs, when `--verbose` is set, go to stderr. Content-Length frames are accepted on input.

Claude Desktop, and any other MCP client that launches a stdio server, can use:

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

Replace `--demo` with `--catalog` and a STAC API root when you want a remote catalogue.

Supported protocol versions are `2024-11-05`, `2025-03-26`, and `2025-06-18`.

Tool results use one envelope:

```json
{"ok": true, "result": {}}
```

```json
{"ok": false, "error": {"code": "window_too_large", "message": "..."}}
```

A safety refusal is a normal tool result (`isError` false) so the caller can read the code. `unknown_tool` and `invalid_arguments` are protocol errors (`isError` true) and still use the same envelope.

## Conformance

`geo-mcp-conformance` starts a server, calls `initialize` and `tools/list`, then runs each check. A missing tool fails that check. A transport failure is an error. The scorecard lists both.

```bash
geo-mcp-conformance list-checks --suite core
geo-mcp-conformance run --server "python -m eo_data_mcp serve --demo" --suite core --format json --output scorecard.json
```

`--tool-map` is a JSON object from the canonical tool name to the name that server exposes. `--in-process` runs the reference server without a subprocess and defaults to the demo catalogue.

### Core checks

The core suite has 20 checks. Extended checks cover the same rules on more cases. Run `--suite all` for both.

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

## Development

```bash
pip install -e ".[dev]"
pytest
python -m eo_data_mcp tools
python -m geo_mcp_conformance run --in-process --suite all --format json
```

The tests use the demo catalogue only. They do not call a public STAC API.

## Related specifications

This server follows the public [STAC](https://github.com/radiantearth/stac-spec) and [STAC API](https://github.com/radiantearth/stac-api-spec) documents and the [Model Context Protocol](https://modelcontextprotocol.io) stdio transport. The built-in CRS table is a documented subset of EPSG and OGC definitions, not a full registry. Unknown codes stay unknown.
