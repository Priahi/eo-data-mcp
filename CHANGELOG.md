# Changelog

## 0.1.0

First public release.

- `eo-data-mcp` serves STAC search, item and asset inspection, CRS and bbox checks, licence reporting, provenance, and pixel-window planning over MCP stdio.
- `geo-mcp-conformance` runs the core and extended suites and writes a JSON or Markdown scorecard.
- The package ships a synthetic offline catalogue. Remote STAC reads use a byte cap, a timeout, and a process-local rate limit.
- Search page size and planned windows are capped. `plan_asset_window` reports a pixel window and sets `fetched` to false.
- Upstream HTTP 429, timeouts, and connection failures are returned as tool errors. A catalogue URL with a username or password is refused, and redirects stay on http or https.
