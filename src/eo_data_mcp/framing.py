"""Newline-delimited JSON-RPC, plus Content-Length frames on input."""

from __future__ import annotations

from collections.abc import Iterator
from typing import TextIO

_MAX_MESSAGE_BYTES = 1_000_000


def iter_messages(stdin: TextIO) -> Iterator[str]:
    """Yield MCP messages from stdio.

    Current MCP stdio uses one JSON value per line. Content-Length framing is
    accepted on input so either client style can open the server. Output is
    always one JSON line.
    """
    while True:
        line = stdin.readline()
        if line == "":
            return
        header = line.lstrip("\ufeff")
        if header.lower().startswith("content-length:"):
            yield _read_framed(stdin, header)
            continue
        if line.strip() == "":
            continue
        if len(line.encode("utf-8")) > _MAX_MESSAGE_BYTES:
            raise ValueError("message exceeds 1000000 bytes")
        yield line


def _read_framed(stdin: TextIO, first: str) -> str:
    length = _content_length(first)
    while True:
        header = stdin.readline()
        if header == "":
            raise EOFError("unexpected end of frame headers")
        if header in {"\n", "\r\n"}:
            break
        if header.lower().lstrip("\ufeff").startswith("content-length:"):
            length = _content_length(header)
    if length > _MAX_MESSAGE_BYTES:
        raise ValueError("framed message exceeds 1000000 bytes")
    body = stdin.read(length)
    if len(body) < length:
        raise EOFError("short framed body")
    return body


def _content_length(header: str) -> int:
    raw = header.split(":", 1)[1].strip()
    if not raw.isdigit():
        raise ValueError("invalid content-length")
    return int(raw)
