from __future__ import annotations

import string
from datetime import date
from datetime import datetime
from datetime import time
from typing import Any

from tomlkit._utils import _BASIC_ESCAPE_TRANS
from tomlkit.items import _format_datetime
from tomlkit.items import _format_time

_BARE_KEY_CHARS = frozenset(string.ascii_letters + string.digits + "-_")


class _Fallback(Exception):
    pass


def _dict_sort_key(item: tuple[Any, Any]) -> Any:
    if type(item[0]) is not str:
        raise _Fallback
    return (type(item[1]) is dict, item[0])


def _aot_unsorted_key(item: tuple[Any, Any]) -> Any:
    return type(item[1]) is dict


def _first_sort_key(item: tuple[Any, Any]) -> Any:
    if type(item[0]) is not str:
        raise _Fallback
    return item[0]


def _fmt_inline(
    v: Any,
    sort_keys: bool,
    _str: Any = str,
    _int: Any = int,
    _bool: Any = bool,
    _float: Any = float,
    _list: Any = list,
    _tuple: Any = tuple,
    _dict: Any = dict,
    _dt: Any = datetime,
    _d: Any = date,
    _t: Any = time,
    _trans: Any = _BASIC_ESCAPE_TRANS,
) -> str:
    t = type(v)
    if t is _str:
        if '"' not in v and "\\" not in v and v.isprintable():
            return f'"{v}"'
        return f'"{v.translate(_trans)}"'
    if t is _int:
        return _str(v)
    if t is _bool:
        return "true" if v else "false"
    if t is _float:
        return _str(v)
    if t is _list or t is _tuple:
        if not v:
            return "[]"
        return (
            "["
            + ", ".join(
                _fmt_inline_table(x, sort_keys, True)
                if type(x) is _dict
                else _fmt_inline(x, False)
                for x in v
            )
            + "]"
        )
    if t is _dict:
        return _fmt_inline_table(v, sort_keys, False)
    if t is _dt:
        return _format_datetime(v).replace("+00:00", "Z")
    if t is _d:
        return v.isoformat()
    if t is _t:
        return _format_time(v)
    raise _Fallback


def _fmt_inline_table(
    d: dict[Any, Any],
    sort_keys: bool,
    in_array: bool,
    _str: Any = str,
    _bare: Any = _BARE_KEY_CHARS.issuperset,
    _trans: Any = _BASIC_ESCAPE_TRANS,
) -> str:
    if not d:
        return "{}"
    if sort_keys:
        entries: Any = sorted(
            d.items(), key=_first_sort_key if in_array else _dict_sort_key
        )
    else:
        entries = d.items()
    sep = ", " if in_array else ","
    pairs: list[str] = []
    pairs_append = pairs.append
    for k, v in entries:
        if type(k) is not _str:
            raise _Fallback
        if (k.isascii() and k.isidentifier()) or (bool(k) and _bare(k)):
            fk = k
        elif '"' not in k and "\\" not in k and k.isprintable():
            fk = f'"{k}"'
        else:
            fk = f'"{k.translate(_trans)}"'
        pairs_append(f"{fk} = {_fmt_inline(v, sort_keys)}")
    return "{" + sep.join(pairs) + "}"


def _write_dict_body(
    out: list[str],
    d: dict[Any, Any],
    prefix: str | None,
    sort_keys: bool,
    is_aot_elem: bool,
    emit_own_header: bool,
    own_indent: str,
    _str: Any = str,
    _int: Any = int,
    _bool: Any = bool,
    _float: Any = float,
    _dict: Any = dict,
    _list: Any = list,
    _tuple: Any = tuple,
    _dt: Any = datetime,
    _d: Any = date,
    _t: Any = time,
    _bare: Any = _BARE_KEY_CHARS.issuperset,
    _trans: Any = _BASIC_ESCAPE_TRANS,
) -> None:
    if sort_keys:
        entries: Any = sorted(d.items(), key=_dict_sort_key)
    elif is_aot_elem:
        entries = sorted(d.items(), key=_aot_unsorted_key)
    else:
        entries = d.items()

    out_append = out.append
    hdr_idx = -1
    if is_aot_elem:
        out_append(f"{own_indent}[[{prefix}]]\n")
    elif emit_own_header:
        hdr_idx = len(out)
        out_append("")
    start_len = len(out)

    sub_items: list[tuple[bool, str, Any, bool]] = []
    idx = 0
    for k, v in entries:
        if type(k) is not _str:
            raise _Fallback
        if (k.isascii() and k.isidentifier()) or (bool(k) and _bare(k)):
            fk = k
        elif '"' not in k and "\\" not in k and k.isprintable():
            fk = f'"{k}"'
        else:
            fk = f'"{k.translate(_trans)}"'

        vt = type(v)
        if vt is _str:
            if '"' not in v and "\\" not in v and v.isprintable():
                out_append(f'{fk} = "{v}"\n')
            else:
                out_append(f'{fk} = "{v.translate(_trans)}"\n')
        elif vt is _int:
            out_append(f"{fk} = {v}\n")
        elif vt is _bool:
            out_append(f"{fk} = {'true' if v else 'false'}\n")
        elif vt is _float:
            out_append(f"{fk} = {v}\n")
        elif vt is _dict:
            sub_items.append((False, fk, v, idx > 0))
        elif vt is _list or vt is _tuple:
            if v and type(v[0]) is _dict and all(type(x) is _dict for x in v):
                sub_items.append((True, fk, v, idx > 0))
            else:
                out_append(f"{fk} = {_fmt_inline(v, sort_keys)}\n")
        elif vt is _dt:
            out_append(f"{fk} = {_format_datetime(v).replace('+00:00', 'Z')}\n")
        elif vt is _d:
            out_append(f"{fk} = {v.isoformat()}\n")
        elif vt is _t:
            out_append(f"{fk} = {_format_time(v)}\n")
        else:
            raise _Fallback
        idx += 1

    has_scalars = len(out) > start_len
    if has_scalars and sub_items and not sub_items[0][3] and not sub_items[0][0]:
        is_aot0, fk0, v0, _ = sub_items[0]
        sub_items[0] = (is_aot0, fk0, v0, True)

    if hdr_idx >= 0:
        if has_scalars or not sub_items:
            out[hdr_idx] = f"{own_indent}[{prefix}]\n"
        elif own_indent:
            out[hdr_idx] = own_indent
        else:
            out.pop()

    for is_aot, fk, sub_v, indent_nl in sub_items:
        full_k = f"{prefix}.{fk}" if prefix is not None else fk
        ind = "\n" if indent_nl else ""
        if is_aot:
            first = True
            prev_nonempty = False
            for elem_d in sub_v:
                elem_ind = ind if first else ("\n" if prev_nonempty else "")
                first = False
                prev_nonempty = bool(elem_d)
                _write_dict_body(
                    out, elem_d, full_k, sort_keys, True, False, elem_ind
                )
        else:
            _write_dict_body(
                out, sub_v, full_k, sort_keys, False, True, ind
            )


def dumps_dict(data: dict[Any, Any], sort_keys: bool = False) -> str | None:
    if not data:
        return ""
    out: list[str] = []
    try:
        _write_dict_body(out, data, None, sort_keys, False, False, "")
    except _Fallback:
        return None
    return "".join(out)
