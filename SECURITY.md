# Security

## Supported versions

| Version | Supported |
|---|---|
| 0.1.x | yes |

## Reporting a vulnerability

Report a vulnerability through [GitHub private vulnerability reporting](https://github.com/Priahi/eo-data-mcp/security) on `Priahi/eo-data-mcp`. Use a public issue for bugs that do not put a deployment at risk.

## What the server does

`eo-data-mcp` is a local stdio process. The operator chooses the catalogue with `--catalog`, `--demo`, or `EO_DATA_MCP_CATALOG`.

Remote reads are HTTP GET requests. Each response is capped by `--max-bytes` (default 32 MiB) and `--timeout` (default 30 seconds). The client reports:

| Code | Meaning |
|---|---|
| `timeout` | The request exceeded `--timeout`, or the API returned HTTP 408 or 504 |
| `network_error` | DNS, connection, or a socket closed before the document was read |
| `upstream_rate_limited` | HTTP 429. `retry_after` is set when the API sent `Retry-After` |
| `http_error` | Another HTTP status, a non-http URL, or a URL that contains a username or password |
| `response_too_large` | The body exceeded `--max-bytes` |
| `rate_limited` | This process used its catalogue-read budget |

The process does not send `Authorization` headers. A catalogue URL that contains a username or password is refused, and the refusal does not echo the secret. Redirects are followed only when the next URL is `http` or `https`, has a host, and has no userinfo. At most five redirects are followed.

Asset `href` values are copied into tool results. Those files are not downloaded.

A local catalogue is a directory of JSON files. A path is read only when the resolved file stays inside that directory. A symlink that points outside the directory is refused.

Catalogue reads are rate limited inside the process (`--rate-limit`, default 60 calls per 60 seconds). `validate_crs`, `validate_bbox`, and `server_limits` do not count. A search that fails argument checks does not count either.

`plan_asset_window` returns pixel offsets and sets `fetched` to false. It does not read raster bytes.

## Operator notes

The catalogue URL is chosen by whoever starts the process. Point it at a STAC API whose terms you accept. The server fetches documents from that host and from http(s) redirects.

`--verbose` writes a ready line to stderr. Tool results are JSON-RPC on stdout. Do not put secrets on the command line.
