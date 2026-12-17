"""Small shared helpers."""

from __future__ import annotations

from typing import NoReturn


def assert_never(value: NoReturn) -> NoReturn:
    """Fail closed when a union gains a variant that a switch does not handle."""
    raise AssertionError(f"unhandled variant: {value!r}")
