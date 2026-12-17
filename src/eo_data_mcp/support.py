"""Small shared helpers."""

from __future__ import annotations

from typing import Any, NoReturn, TypeGuard


def assert_never(value: NoReturn) -> NoReturn:
    """Fail closed when a union gains a variant that a switch does not handle."""
    raise AssertionError(f"unhandled variant: {value!r}")


def is_positive_int(value: object) -> TypeGuard[int]:
    """True for an ``int`` greater than zero. ``bool`` is not accepted."""
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def json_dict(value: object) -> dict[str, Any]:
    """Return ``value`` when it is a string-keyed object, otherwise ``{}``."""
    if not isinstance(value, dict):
        return {}
    return {key: item for key, item in value.items() if isinstance(key, str)}
