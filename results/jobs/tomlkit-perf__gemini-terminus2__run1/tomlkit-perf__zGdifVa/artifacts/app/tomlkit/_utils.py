from __future__ import annotations

import re

from collections.abc import Collection
from collections.abc import Mapping
from datetime import date
from datetime import datetime
from datetime import time
from datetime import timedelta
from datetime import timezone
from typing import Any

from tomlkit._compat import decode


RFC_3339_LOOSE = re.compile(
    "^"
    r"(?P<date>(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2}))?"  # Date
    "("
    "(?P<sep>[Tt ])?"  # Separator
    r"(?P<time>(?P<hour>\d{2}):(?P<minute>\d{2})(:(?P<second>\d{2})(\.(?P<fraction>[0-9]+))?)?)"  # Time
    r"(?P<tz>([Zz])|([\+\-]([01][0-9]|2[0-3]):([0-5][0-9])))?"  # Timezone
    ")?"
    "$"
)

RFC_3339_DATETIME = re.compile(
    "^"
    r"(?P<year>\d{4})-(?P<month>0[1-9]|1[012])-(?P<day>0[1-9]|[12][0-9]|3[01])"  # Date
    "[Tt ]"  # Separator
    r"(?P<hour>[01][0-9]|2[0-3]):(?P<minute>[0-5][0-9])"  # Time
    r"(:(?P<second>[0-5][0-9]|60)(\.(?P<fraction>[0-9]+))?)?"
    r"(?P<tz>([Zz])|([\+\-]([01][0-9]|2[0-3]):([0-5][0-9])))?"  # Timezone
    "$"
)

RFC_3339_DATE = re.compile("^([0-9]+)-(0[1-9]|1[012])-(0[1-9]|[12][0-9]|3[01])$")

RFC_3339_TIME = re.compile(
    r"^(?P<hour>[01][0-9]|2[0-3]):(?P<minute>[0-5][0-9])"
    r"(:(?P<second>[0-5][0-9]|60)(\.(?P<fraction>[0-9]+))?)?$"
)

_utc = timezone(timedelta(), "UTC")


def _parse_dt_match(m: re.Match[str]) -> datetime:
    year = int(m.group("year"))
    month = int(m.group("month"))
    day = int(m.group("day"))
    hour = int(m.group("hour"))
    minute = int(m.group("minute"))
    second = int(m.group("second") or 0)
    frac = m.group("fraction")
    microsecond = int(frac[:6].ljust(6, "0")) if frac else 0
    tz = m.group("tz")
    if tz:
        if tz == "Z" or tz == "z":
            tzinfo: timezone = _utc
        else:
            offset = timedelta(seconds=int(tz[1:3]) * 3600 + int(tz[4:6]) * 60)
            if tz[0] == "-":
                offset = -offset
            tzinfo = timezone(offset, tz)
        return datetime(year, month, day, hour, minute, second, microsecond, tzinfo)
    return datetime(year, month, day, hour, minute, second, microsecond)


def parse_rfc3339(string: str) -> datetime | date | time:
    n = len(string)
    if n == 10 and string[4] == "-":
        m = RFC_3339_DATE.match(string)
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    elif n >= 5 and string[2] == ":":
        m = RFC_3339_TIME.match(string)
        if m:
            hour = int(m.group("hour"))
            minute = int(m.group("minute"))
            second = int(m.group("second") or 0)
            frac = m.group("fraction")
            microsecond = int(frac[:6].ljust(6, "0")) if frac else 0
            return time(hour, minute, second, microsecond)

    m = RFC_3339_DATETIME.match(string)
    if m:
        return _parse_dt_match(m)

    m = RFC_3339_DATE.match(string)
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))

    m = RFC_3339_TIME.match(string)
    if m:
        hour = int(m.group("hour"))
        minute = int(m.group("minute"))
        second = int(m.group("second") or 0)
        frac = m.group("fraction")
        microsecond = int(frac[:6].ljust(6, "0")) if frac else 0
        return time(hour, minute, second, microsecond)

    raise ValueError("Invalid RFC 3339 string")


# https://toml.io/en/v1.0.0#string
CONTROL_CHARS = frozenset(chr(c) for c in range(0x20)) | {chr(0x7F)}
_escaped = {
    "b": "\b",
    "t": "\t",
    "n": "\n",
    "f": "\f",
    "r": "\r",
    "e": "\x1b",
    '"': '"',
    "\\": "\\",
}
_compact_escapes = {
    **{v: f"\\{k}" for k, v in _escaped.items() if k != "e"},
    '"""': '""\\"',
}
_basic_escapes = CONTROL_CHARS | {'"', "\\"}

_BASIC_ESCAPE_TRANS = str.maketrans(
    {
        **{c: f"\\u{ord(c):04x}" for c in CONTROL_CHARS},
        "\b": "\\b",
        "\t": "\\t",
        "\n": "\\n",
        "\f": "\\f",
        "\r": "\\r",
        '"': '\\"',
        "\\": "\\\\",
    }
)


def validate_comment(comment: str, *, multiline: bool = False) -> None:
    """Reject forbidden controls, optionally allowing LF and CRLF line endings."""
    if not multiline and ("\n" in comment or "\r" in comment):
        raise ValueError("Comment cannot contain line breaks")
    cleaned = comment.replace("\r\n", "\n") if "\r" in comment else comment
    if cleaned.isprintable():
        return
    for char in cleaned:
        if char in CONTROL_CHARS and char not in "\t\n":
            raise ValueError(f"Comment cannot contain control character {char!r}")


def _unicode_escape(seq: str) -> str:
    return "".join(f"\\u{ord(c):04x}" for c in seq)


def _escape_match(match: re.Match[str]) -> str:
    seq = match.group()
    return _compact_escapes.get(seq) or _unicode_escape(seq)


def escape_string(s: str, escape_sequences: Collection[str] = _basic_escapes) -> str:
    if escape_sequences is _basic_escapes:
        if type(s) is str:
            if '"' not in s and "\\" not in s and s.isprintable():
                return s
            return s.translate(_BASIC_ESCAPE_TRANS)
        s = decode(s)
        s_plain = s if type(s) is str else str(s)
        if '"' not in s_plain and "\\" not in s_plain and s_plain.isprintable():
            return s_plain
        return s_plain.translate(_BASIC_ESCAPE_TRANS)

    s = decode(s)

    found_sequences = [seq for seq in escape_sequences if seq in s]
    if not found_sequences:
        return s if type(s) is str else str(s)

    pattern = "|".join(
        re.escape(seq) for seq in sorted(found_sequences, key=len, reverse=True)
    )
    return re.sub(pattern, _escape_match, s)


def merge_dicts(d1: dict[str, Any], d2: dict[str, Any]) -> None:
    for k, v in d2.items():
        if k in d1 and isinstance(d1[k], dict) and isinstance(v, Mapping):
            merge_dicts(d1[k], dict(v))
        elif k in d1 and type(d1[k]) is list and type(v) is list:
            d1[k].extend(v)
        else:
            d1[k] = d2[k]
