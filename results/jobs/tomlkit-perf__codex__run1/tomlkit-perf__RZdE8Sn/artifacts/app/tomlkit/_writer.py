"""Serialization of plain builtins without constructing an editable document."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from datetime import datetime
from datetime import time
from datetime import timezone
from typing import Any

from tomlkit._utils import escape_string
from tomlkit.items import _BARE_KEY_CHARS
from tomlkit.items import _format_datetime
from tomlkit.items import _format_time


class _Unsupported(Exception):
    pass


def _key(value: Any) -> str:
    if type(value) is not str:
        raise _Unsupported
    if value and _BARE_KEY_CHARS.issuperset(value):
        return str(value)
    return '"' + escape_string(value) + '"'


def _aot(value: Any) -> bool:
    return (
        type(value) in (list, tuple)
        and bool(value)
        and all(type(v) is dict for v in value)
    )


def _value(value: Any, depth: int = 0) -> str:
    kind = type(value)
    if kind is str:
        return '"' + escape_string(value) + '"'
    if kind is bool:
        return "true" if value else "false"
    if kind in (int, float):
        return str(value)
    if kind is datetime:
        if value.tzinfo is not None and type(value.tzinfo) is not timezone:
            raise _Unsupported
        return _format_datetime(value).replace("+00:00", "Z")
    if kind is date:
        return str(value.isoformat())
    if kind is time:
        return _format_time(value)
    if kind in (list, tuple):
        if depth >= 32:
            raise _Unsupported
        return (
            "["
            + ", ".join(
                _inline(v, True, depth + 1) if type(v) is dict else _value(v, depth + 1)
                for v in value
            )
            + "]"
        )
    if kind is dict:
        if depth >= 32:
            raise _Unsupported
        return _inline(value, False, depth + 1)
    raise _Unsupported


def _inline(value: dict[str, Any], new: bool, depth: int = 0) -> str:
    separator = ", " if new else ","
    return (
        "{"
        + separator.join(
            _key(k) + " = " + _value(v, depth + 1) for k, v in value.items()
        )
        + "}"
    )


def _table(
    value: dict[str, Any], path: str, indent: str, aot: bool = False, depth: int = 0
) -> str:
    if depth >= 32:
        raise _Unsupported
    scalars = []
    children = []
    entries: Iterable[tuple[str, Any]] = value.items()
    if aot:
        # The editable AoT constructor places dict-valued entries last.
        entries = sorted(entries, key=lambda kv: type(kv[1]) is dict)
    for position, (k, v) in enumerate(entries):
        key = _key(k)
        if type(v) is dict or _aot(v):
            children.append((key, v, position > 0))
        else:
            scalars.append(key + " = " + _value(v) + "\n")

    parts = []
    if aot:
        parts.append(indent + "[[" + path + "]]\n")
    elif path and (scalars or not children):
        parts.append(indent + "[" + path + "]\n")
    else:
        parts.append(indent)
    parts.extend(scalars)
    for i, (key, child, preceded) in enumerate(children):
        child_path = path + "." + key if path else key
        child_indent = "\n" if scalars or i else ""
        if type(child) is dict:
            parts.append(_table(child, child_path, child_indent, depth=depth + 1))
        else:
            for j, element in enumerate(child):
                element_indent = (
                    ("\n" if preceded else "")
                    if j == 0
                    else ("\n" if child[j - 1] else "")
                )
                parts.append(
                    _table(element, child_path, element_indent, True, depth + 1)
                )
    return "".join(parts)


def _dumps(value: dict[str, Any]) -> str:
    try:
        return _table(value, "", "")
    except RecursionError:
        # Let the document constructor report recursive or excessively deep
        # input through its usual exception path.
        raise _Unsupported from None
