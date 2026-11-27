from __future__ import annotations

import datetime
import re
import string

from typing import Any
from typing import Callable

from tomlkit._compat import decode
from tomlkit._utils import RFC_3339_LOOSE
from tomlkit._utils import _escaped
from tomlkit._utils import parse_rfc3339
from tomlkit.container import Container
from tomlkit.exceptions import EmptyKeyError
from tomlkit.exceptions import EmptyTableNameError
from tomlkit.exceptions import InternalParserError
from tomlkit.exceptions import InvalidCharInStringError
from tomlkit.exceptions import InvalidControlChar
from tomlkit.exceptions import InvalidDateError
from tomlkit.exceptions import InvalidDateTimeError
from tomlkit.exceptions import InvalidNumberError
from tomlkit.exceptions import InvalidTimeError
from tomlkit.exceptions import InvalidUnicodeValueError
from tomlkit.exceptions import ParseError
from tomlkit.exceptions import UnexpectedCharError
from tomlkit.exceptions import UnexpectedEofError
from tomlkit.items import AoT
from tomlkit.items import Array
from tomlkit.items import Bool
from tomlkit.items import BoolType
from tomlkit.items import Comment
from tomlkit.items import Date
from tomlkit.items import DateTime
from tomlkit.items import DottedKey
from tomlkit.items import Float
from tomlkit.items import InlineTable
from tomlkit.items import Integer
from tomlkit.items import Item
from tomlkit.items import Key
from tomlkit.items import KeyType
from tomlkit.items import Null
from tomlkit.items import SingleKey
from tomlkit.items import String
from tomlkit.items import StringType
from tomlkit.items import Table
from tomlkit.items import Time
from tomlkit.items import Trivia
from tomlkit.items import Whitespace
from tomlkit.items import _fast_bare_key
from tomlkit.items import _fast_quoted_key
from tomlkit.items import _fast_bool
from tomlkit.items import _fast_float
from tomlkit.items import _fast_inline_table
from tomlkit.items import _fast_table
from tomlkit.items import _fast_int
from tomlkit.items import _fast_string
from tomlkit.items import _fast_ws
from tomlkit.items import _new_trivia
from tomlkit.source import Source
from tomlkit.toml_document import TOMLDocument


CTRL_I = 0x09  # Tab
CTRL_J = 0x0A  # Line feed
CTRL_M = 0x0D  # Carriage return
CTRL_CHAR_LIMIT = 0x1F
CHR_DEL = 0x7F

_SPACES = frozenset(" \t")
_NL = frozenset("\n\r")
_WS = _SPACES | _NL
_KV = frozenset("= \t")
_NUM_STOP = frozenset(" \t\n\r#,]}")
_HEX_CHARS = frozenset("0123456789abcdefABCDEF")

# Precompiled C regexes for bulk scanning directly on (s, idx)
_SPACES_RE = re.compile(r"[ \t]*")
_WS_RE = re.compile(r"[ \t\n\r]*")
_BLANK_LINES_RE = re.compile(r"(?:[ \t]*(?:\n|\r\n))+")
_BARE_KEY_FAST_RE = re.compile(r"[A-Za-z0-9_-]+")
_SIMPLE_BARE_KV_RE = re.compile(r"([A-Za-z0-9_-]+)[ 	]*(=[ 	]*)")
_BARE_KEY_OR_SPACE_RE = re.compile(r"[A-Za-z0-9_ \t-]*")
_NUM_TOKEN_RE = re.compile(r"[^ \t\n\r#,\]}]*")
_DATE_TAIL_RE = re.compile(r"[^\t\n\r#,\]}]*")

_SLB_CHUNK_RE = re.compile(r'[^"\\\x00-\x08\x0a-\x1f\x7f]+')
_MLB_CHUNK_RE = re.compile(r'[^"\\\x00-\x08\x0b\x0c\x0e-\x1f\x7f\r]+')
_MLL_CHUNK_RE = re.compile(r"[^'\x00-\x08\x0b\x0c\x0e-\x1f\x7f\r]+")

_UNDERSCORE_DEC_RE = re.compile(r"(?<=[0-9])_(?=[0-9])")
_UNDERSCORE_BIN_RE = re.compile(r"(?<=[01])_(?=[01])")
_UNDERSCORE_OCT_RE = re.compile(r"(?<=[0-7])_(?=[0-7])")
_UNDERSCORE_HEX_RE = re.compile(r"(?i)(?<=[0-9a-f])_(?=[0-9a-f])")

_EOF = Source.EOF
_WS_SPACE = _fast_ws(" ")
_WS_COMMA = _fast_ws(",")
_WS_SPACE_COMMA = _fast_ws(" ,")
_WS_NL = _fast_ws("\n")
_WS_NL2 = _fast_ws("\n\n")


def _subtree_clean(body: list[tuple[Key | None, Item]]) -> bool:
    for _, cv in body:
        if cv._is_table:
            if cv._is_super_table:
                if not _subtree_clean(cv._value._body):
                    return False
            elif cv._raw_src is None:
                return False
        elif cv._is_aot:
            if not cv._body or any(t._raw_src is None for t in cv._body):
                return False
    return True


class Parser:
    """
    Parser for TOML documents.
    """

    MAX_NESTING_DEPTH = 100

    def __init__(self, string: str | bytes) -> None:
        decoded = decode(string)
        s = decoded if type(decoded) is str else str(decoded)
        self._s: str = s
        self._n: int = len(s)
        self._idx: int = 0
        self._marker: int = 0
        self._aot_stack: list[Key] = []
        self._nesting_depth: int = 0
        self._peek_cache: tuple[int, bool, Key, int] | None = None

    @property
    def _current(self) -> str:
        idx = self._idx
        return self._s[idx] if idx < self._n else _EOF

    def extract(self) -> str:
        return self._s[self._marker : self._idx]

    def inc(self, exception: type[ParseError] | None = None) -> bool:
        nxt = self._idx + 1
        if nxt < self._n:
            self._idx = nxt
            return True
        self._idx = self._n
        if exception:
            raise self.parse_error(exception) from None
        return False

    def inc_n(self, n: int, exception: type[ParseError] | None = None) -> bool:
        target = self._idx + n
        if target < self._n:
            self._idx = target
            return True
        # Step one by one if near/past end to match exact exception position
        return all(self.inc(exception=exception) for _ in range(n))

    def consume(self, chars: str, min: int = 0, max: int = -1) -> None:
        s = self._s
        n = self._n
        idx = self._idx
        while idx < n and s[idx] in chars and max != 0:
            min -= 1
            max -= 1
            idx += 1
        self._idx = idx
        if min > 0:
            raise self.parse_error(UnexpectedCharError, self._current)

    def end(self) -> bool:
        return self._idx >= self._n

    def mark(self) -> None:
        self._marker = self._idx

    def _to_linecol(self) -> tuple[int, int]:
        lines = self._s.splitlines(keepends=True)
        cur = 0
        idx = self._idx
        for i, line in enumerate(lines):
            ll = len(line)
            if cur + ll > idx:
                return (i + 1, idx - cur)
            cur += ll
        return len(lines), 0

    def parse_error(
        self,
        exception: type[ParseError] = ParseError,
        *args: Any,
        **kwargs: Any,
    ) -> ParseError:
        line, col = self._to_linecol()
        return exception(line, col, *args, **kwargs)

    def parse(self) -> TOMLDocument:
        body = TOMLDocument(True)
        s = self._s
        n = self._n

        # Take all keyvals outside of tables/AoTs.
        while self._idx < n:
            if s[self._idx] == "[":
                break
            item = self._parse_item()
            if item is None:
                break
            key, value = item
            if (key is not None and key.is_multi()) or not self._merge_ws(value, body):
                try:
                    body.append(key, value)
                except Exception as e:
                    raise self.parse_error(ParseError, str(e)) from e
            self._marker = self._idx

        while self._idx < n:
            key, value = self._parse_table()
            if value._is_table and value._is_aot_element:
                value = self._parse_aot(value, key)
            try:
                body.append(key, value)
            except Exception as e:
                raise self.parse_error(ParseError, str(e)) from e

        body.parsing(False)
        return body

    def _merge_ws(self, item: Item, container: Container) -> bool:
        if not item._is_ws:
            return False
        cbody = container._body
        if not cbody:
            return False
        last = cbody[-1][1]
        if not last._is_ws:
            return False
        start = self._idx - (len(last._s) + len(item._s))
        cbody[-1] = (cbody[-1][0], _fast_ws(self._s[start : self._idx]))
        return True

    def _is_child(self, parent: Key, child: Key) -> bool:
        pk = parent._keys
        ck = child._keys
        lp = len(pk)
        return len(ck) > lp and ck[:lp] == pk

    def _parse_item(self) -> tuple[Key | None, Item] | None:
        s = self._s
        n = self._n
        idx = self._idx
        if idx >= n:
            return None
        self._marker = idx
        c = s[idx]

        # Fast path 1: starts directly with a bare/quoted key char (most common!)
        if c not in " \t\n\r#[":
            return self._parse_key_value_at("", idx)

        # Fast path 2: table bracket right at start of line
        if c == "[":
            return None

        # Bulk consume blank lines (`[ \t]*(\n|\r\n)`)
        bm = _BLANK_LINES_RE.match(s, idx)
        if bm is not None:
            end_bl = bm.end()
            self._idx = end_bl
            bl_len = end_bl - idx
            if bl_len == 1:
                return None, _WS_NL
            if bl_len == 2 and s[idx:end_bl] == "\n\n":
                return None, _WS_NL2
            return None, _fast_ws(s[idx:end_bl])

        # Scan leading spaces/tabs on this line
        ws_end = _SPACES_RE.match(s, idx).end()
        if ws_end >= n:
            self._idx = n
            return None, _fast_ws(s[idx:n])

        c = s[ws_end]
        if c == "#":
            indent = s[idx:ws_end]
            self._idx = ws_end
            cws, comment, trail = self._parse_comment_trail()
            return None, Comment(_new_trivia(indent, cws, comment, trail))
        if c == "[":
            # Leave _marker at `idx` so _parse_table extracts `indent`!
            self._idx = ws_end
            return None
        if c == "\r":
            # _BLANK_LINES_RE didn't match, so this MUST be a lone CR (not CRLF)!
            self._idx = ws_end + 1 if ws_end + 1 <= n else n
            raise self.parse_error(InvalidControlChar, CTRL_M, "documents")
        # Beginning of indented KV pair!
        return self._parse_key_value_at(s[idx:ws_end], ws_end)

    def _parse_comment_trail(self, parse_trail: bool = True) -> tuple[str, str, str]:
        s = self._s
        n = self._n
        idx = self._idx
        if idx >= n:
            return "", "", ""

        c = s[idx]
        if c == "\n":
            if parse_trail:
                self._idx = idx + 1
                return "", "", "\n"
            return "", "", ""

        ws_end = _SPACES_RE.match(s, idx).end() if c in " \t" else idx
        if ws_end >= n:
            self._idx = n
            return "", "", (s[idx:n] if parse_trail and ws_end > idx else "")

        cw = s[ws_end]
        if cw == "\n":
            if parse_trail:
                self._idx = ws_end + 1
                return "", "", s[idx : ws_end + 1]
            self._idx = ws_end
            return "", "", ""

        if cw == "#":
            nl = s.find("\n", ws_end + 1)
            end_c = n if nl == -1 else nl
            seg = s[ws_end:end_c]
            if "\r" not in seg and seg.isprintable():
                cws = s[idx:ws_end]
                if not parse_trail:
                    self._idx = end_c
                    return cws, seg, ""
                if nl != -1:
                    self._idx = nl + 1
                    return cws, seg, "\n"
                self._idx = n
                return cws, seg, ""

        # Slow/general path: handles CR/CRLF, tabs in comments, invalid chars/control chars
        return self._parse_comment_trail_slow(parse_trail)

    def _parse_comment_trail_slow(self, parse_trail: bool) -> tuple[str, str, str]:
        s = self._s
        n = self._n
        comment = ""
        comment_ws = ""
        self._marker = self._idx

        while self._idx < n:
            c = s[self._idx]
            if c == "\n":
                break
            elif c == "#":
                comment_ws = s[self._marker : self._idx]
                c_start = self._idx
                self._idx += 1  # Skip #
                while self._idx < n:
                    ch = s[self._idx]
                    if ch == "\n" or ch == "\r":
                        break
                    code = ord(ch)
                    if code == CHR_DEL or (code <= CTRL_CHAR_LIMIT and code != CTRL_I):
                        raise self.parse_error(InvalidControlChar, code, "comments")
                    self._idx += 1
                comment = s[c_start : self._idx]
                self._marker = self._idx
                break
            elif c == " " or c == "\t":
                self._idx += 1
            elif c == "\r":
                if self._idx + 1 >= n or s[self._idx + 1] != "\n":
                    self._idx = self._idx + 1 if self._idx + 1 <= n else n
                    raise self.parse_error(InvalidControlChar, CTRL_M, "comments")
                self._idx += 1
            else:
                raise self.parse_error(UnexpectedCharError, c)

        trail = ""
        if parse_trail:
            if self._idx < n:
                self._idx = _SPACES_RE.match(s, self._idx).end()
            if self._idx < n and s[self._idx] == "\r":
                if self._idx + 1 >= n or s[self._idx + 1] != "\n":
                    self._idx = self._idx + 1 if self._idx + 1 <= n else n
                    raise self.parse_error(InvalidControlChar, CTRL_M, "documents")
                self._idx += 1
            if self._idx < n and s[self._idx] == "\n":
                self._idx += 1
            if self._idx != self._marker or (self._idx < n and s[self._idx] in _WS):
                trail = s[self._marker : self._idx]

        return comment_ws, comment, trail

    def _parse_key_value(self, parse_comment: bool = False) -> tuple[Key, Item]:
        s = self._s
        idx = self._idx
        if idx < self._n and s[idx] <= " ":
            ws_end = _SPACES_RE.match(s, idx).end()
            return self._parse_key_value_at(s[idx:ws_end], ws_end, parse_comment)
        return self._parse_key_value_at("", idx, parse_comment)

    def _parse_key_value_at(
        self,
        indent: str,
        idx: int,
        parse_comment: bool = True,
        _sk_new: Any = SingleKey.__new__,
        _BARE: KeyType = KeyType.Bare,
    ) -> tuple[Key, Item]:
        s = self._s
        n = self._n

        # Ultra-fast path 1: any bare key with arbitrary spacing around `=`
        if idx < n:
            c0 = s[idx]
            if c0 != '"' and c0 != "'":
                m = _SIMPLE_BARE_KV_RE.match(s, idx)
                if m is not None:
                    kend = m.end(1)
                    eq_pos = m.start(2)
                    val_pos = m.end(2)
                    sk = _sk_new(SingleKey)
                    sk.t = _BARE
                    sk.sep = s[eq_pos:val_pos]
                    sk.key = s[idx:kend]
                    sk._original = s[idx:eq_pos]
                    sk._keys = [sk]
                    sk._dotted = False
                    self._idx = val_pos
                    val = self._parse_value()
                    if parse_comment:
                        cur_i = self._idx
                        if cur_i < n and s[cur_i] == "\n":
                            self._idx = cur_i + 1
                            if indent:
                                val._trivia.indent = indent
                            return sk, val
                        vt = val._trivia
                        cws, comment, trail = self._parse_comment_trail()
                        if not vt.comment_ws:
                            vt.comment_ws = cws
                        vt.comment = comment
                        vt.trail = trail
                        if indent:
                            vt.indent = indent
                    else:
                        vt = val._trivia
                        vt.trail = ""
                        if indent:
                            vt.indent = indent
                    return sk, val
            else:
                # Ultra-fast path 2: simple single-line quoted key (`"k" = v` or `'k' = v`)
                if idx + 1 < n and (s[idx + 1] != c0 or (idx + 2 < n and s[idx + 2] != c0)):
                    qend = s.find(c0, idx + 1)
                    if qend != -1:
                        qraw = s[idx + 1 : qend]
                        if (c0 == "'" or "\\" not in qraw) and qraw.isprintable():
                            after_q = qend + 1
                            ws1_end = _SPACES_RE.match(s, after_q).end() if (after_q < n and s[after_q] in " \t") else after_q
                            if ws1_end < n and s[ws1_end] == "=":
                                ws2_start = ws1_end + 1
                                ws2_end = _SPACES_RE.match(s, ws2_start).end() if (ws2_start < n and s[ws2_start] in " \t") else ws2_start
                                kt = KeyType.Basic if c0 == '"' else KeyType.Literal
                                key = _fast_quoted_key(qraw, kt, s[ws1_end:ws2_end], s[idx:ws1_end])
                                self._idx = ws2_end
                                val = self._parse_value()
                                vt = val._trivia
                                if parse_comment:
                                    cws, comment, trail = self._parse_comment_trail()
                                    if not vt.comment_ws:
                                        vt.comment_ws = cws
                                    vt.comment = comment
                                    vt.trail = trail
                                else:
                                    vt.trail = ""
                                vt.indent = indent
                                return key, val

        # General path
        self._idx = idx
        key = self._parse_key()
        sep_start = self._idx
        idx = sep_start
        found_equals = idx < n and s[idx] == "="
        if idx < n and s[idx] in _KV:
            idx += 1
            while idx < n and s[idx] in _KV:
                if s[idx] == "=":
                    if found_equals:
                        self._idx = idx
                        raise self.parse_error(UnexpectedCharError, "=")
                    found_equals = True
                idx += 1
        self._idx = idx
        if not found_equals:
            raise self.parse_error(UnexpectedCharError, self._current)

        sep_str = s[sep_start:idx]
        if not key.sep:
            key.sep = sep_str
        else:
            key.sep += sep_str

        val = self._parse_value()
        vt = val._trivia
        if parse_comment:
            cws, comment, trail = self._parse_comment_trail()
            if not vt.comment_ws:
                vt.comment_ws = cws
            vt.comment = comment
            vt.trail = trail
        else:
            vt.trail = ""
        vt.indent = indent
        return key, val

    def _parse_key(self) -> Key:
        s = self._s
        n = self._n
        key = self._parse_simple_key()
        if self._idx >= n or s[self._idx] != ".":
            return key
        keys: list[SingleKey] = list(key._keys)
        fragments = 1
        while self._idx < n and s[self._idx] == ".":
            fragments += 1
            if fragments > self.MAX_NESTING_DEPTH:
                raise self.parse_error(
                    ParseError,
                    f"TOML key nested more than {self.MAX_NESTING_DEPTH} levels deep",
                )
            self._idx += 1
            sub = self._parse_simple_key()
            keys.extend(sub._keys)
        return DottedKey(keys, sep=key.sep)

    def _parse_simple_key(self) -> Key:
        s = self._s
        n = self._n
        start = self._idx
        if start < n:
            c0 = s[start]
            if c0 > " " and c0 != '"' and c0 != "'":
                m = _BARE_KEY_FAST_RE.match(s, start)
                if m is not None:
                    end = m.end()
                    if end == n or s[end] not in " \t":
                        self._idx = end
                        ks = s[start:end]
                        return _fast_bare_key(ks, "", ks)
        ws_end = _SPACES_RE.match(s, start).end() if (start < n and s[start] <= " ") else start
        self._marker = start
        self._idx = ws_end
        if ws_end < n and (s[ws_end] == '"' or s[ws_end] == "'"):
            return self._parse_quoted_key()
        end = _BARE_KEY_OR_SPACE_RE.match(s, ws_end).end()
        self._idx = end
        original = s[start:end]
        key_s = original.strip()
        if not key_s:
            raise self.parse_error(EmptyKeyError)
        if " " in key_s or "\t" in key_s:
            raise self.parse_error(ParseError, f'Invalid key "{key_s}"')
        return _fast_bare_key(key_s, "", original)

    def _parse_quoted_key(self) -> Key:
        s = self._s
        n = self._n
        original = s[self._marker : self._idx]
        quote_style = s[self._idx]
        is_basic = quote_style == '"'
        key_type = KeyType.Basic if is_basic else KeyType.Literal
        key_str = self._parse_string(StringType.SLB if is_basic else StringType.SLL)
        if key_str._t.is_multiline():
            raise self.parse_error(UnexpectedCharError, key_str._delim)
        original += key_str._repr
        ws_start = self._idx
        if ws_start < n and s[ws_start] in " \t":
            ws_end = _SPACES_RE.match(s, ws_start).end()
            self._idx = ws_end
            original += s[ws_start:ws_end]
        return SingleKey(str(key_str), t=key_type, sep="", original=original)

    def _parse_value(
        self,
        _str_new: Any = str.__new__,
        _int_new: Any = int.__new__,
        _flt_new: Any = float.__new__,
        _tr_new: Any = Trivia.__new__,
        _SLB: StringType = StringType.SLB,
        _SLL: StringType = StringType.SLL,
    ) -> Item:
        s = self._s
        n = self._n
        idx = self._idx
        self._marker = idx
        if idx >= n:
            raise self.parse_error(UnexpectedCharError, _EOF)
        c = s[idx]

        if c == '"':
            if idx + 1 < n:
                c1 = s[idx + 1]
                if c1 != '"':
                    end = s.find('"', idx + 1)
                    if end != -1:
                        raw = s[idx + 1 : end]
                        if "\\" not in raw and raw.isprintable():
                            self._idx = end + 1
                            tr = _tr_new(Trivia)
                            tr.indent = ""
                            tr.comment_ws = ""
                            tr.comment = ""
                            tr.trail = "\n"
                            obj = _str_new(String, raw)
                            obj._trivia = tr
                            obj._t = _SLB
                            obj._delim = '"'
                            obj._original = raw
                            r = s[idx : end + 1]
                            obj._repr = r
                            obj._raw = r
                            return obj
                elif idx + 2 >= n or s[idx + 2] != '"':
                    self._idx = idx + 2
                    tr = _tr_new(Trivia)
                    tr.indent = ""
                    tr.comment_ws = ""
                    tr.comment = ""
                    tr.trail = "\n"
                    obj = _str_new(String, "")
                    obj._trivia = tr
                    obj._t = _SLB
                    obj._delim = '"'
                    obj._original = ""
                    obj._repr = '""'
                    obj._raw = '""'
                    return obj
            return self._parse_string(_SLB)
        if c == "'":
            if idx + 1 < n:
                c1 = s[idx + 1]
                if c1 != "'":
                    end = s.find("'", idx + 1)
                    if end != -1:
                        raw = s[idx + 1 : end]
                        if raw.isprintable():
                            self._idx = end + 1
                            tr = _tr_new(Trivia)
                            tr.indent = ""
                            tr.comment_ws = ""
                            tr.comment = ""
                            tr.trail = "\n"
                            obj = _str_new(String, raw)
                            obj._trivia = tr
                            obj._t = _SLL
                            obj._delim = "'"
                            obj._original = raw
                            r = s[idx : end + 1]
                            obj._repr = r
                            obj._raw = r
                            return obj
                elif idx + 2 >= n or s[idx + 2] != "'":
                    self._idx = idx + 2
                    tr = _tr_new(Trivia)
                    tr.indent = ""
                    tr.comment_ws = ""
                    tr.comment = ""
                    tr.trail = "\n"
                    obj = _str_new(String, "")
                    obj._trivia = tr
                    obj._t = _SLL
                    obj._delim = "'"
                    obj._original = ""
                    obj._repr = "''"
                    obj._raw = "''"
                    return obj
            return self._parse_string(_SLL)
        if c == "t":
            if s[idx : idx + 4] == "true":
                self._idx = idx + 4
                tr = _tr_new(Trivia)
                tr.indent = ""
                tr.comment_ws = ""
                tr.comment = ""
                tr.trail = "\n"
                b = Bool.__new__(Bool)
                b._trivia = tr
                b._value = True
                b._raw = "true"
                return b
            return self._parse_bool(BoolType.TRUE)
        if c == "f":
            if s[idx : idx + 5] == "false":
                self._idx = idx + 5
                tr = _tr_new(Trivia)
                tr.indent = ""
                tr.comment_ws = ""
                tr.comment = ""
                tr.trail = "\n"
                b = Bool.__new__(Bool)
                b._trivia = tr
                b._value = False
                b._raw = "false"
                return b
            return self._parse_bool(BoolType.FALSE)
        if c == "[":
            return self._parse_array()
        if c == "{":
            return self._parse_inline_table()
        if "0" <= c <= "9":
            end = _NUM_TOKEN_RE.match(s, idx).end()
            self._idx = end
            raw = s[idx:end]
            # Fast decimal unsigned integer or float path
            if raw.isdigit() and (len(raw) == 1 or c != "0") and raw.isascii():
                try:
                    ival = int(raw)
                except ValueError:
                    raise self.parse_error(InvalidNumberError) from None
                tr = _tr_new(Trivia)
                tr.indent = ""
                tr.comment_ws = ""
                tr.comment = ""
                tr.trail = "\n"
                iobj = _int_new(Integer, ival)
                iobj._trivia = tr
                iobj._original = ival
                iobj._raw = raw
                iobj._sign = False
                return iobj
            if (
                "." in raw
                and "_" not in raw
                and ":" not in raw
                and (c != "0" or raw[1] == ".")
                and raw[-1] != "."
                and "e" not in raw
                and "E" not in raw
            ):
                try:
                    fval = float(raw)
                except ValueError:
                    pass
                else:
                    tr = _tr_new(Trivia)
                    tr.indent = ""
                    tr.comment_ws = ""
                    tr.comment = ""
                    tr.trail = "\n"
                    fobj = _flt_new(Float, fval)
                    fobj._trivia = tr
                    fobj._original = fval
                    fobj._raw = raw
                    fobj._sign = False
                    return fobj

            trivia = _new_trivia()
            if (len(raw) >= 10 and raw[4] == "-") or (len(raw) >= 5 and raw[2] == ":"):
                m = RFC_3339_LOOSE.match(raw)
                if m:
                    if m.group("date") and m.group("time"):
                        try:
                            dt = parse_rfc3339(raw)
                            assert isinstance(dt, datetime.datetime)
                            return DateTime(
                                dt.year,
                                dt.month,
                                dt.day,
                                dt.hour,
                                dt.minute,
                                dt.second,
                                dt.microsecond,
                                dt.tzinfo,
                                trivia,
                                raw,
                            )
                        except ValueError:
                            raise self.parse_error(InvalidDateTimeError) from None
                    if m.group("date"):
                        try:
                            dt = parse_rfc3339(raw)
                            assert isinstance(dt, datetime.date)
                            date_item = Date(dt.year, dt.month, dt.day, trivia, raw)
                            self._marker = end
                            tail_end = _DATE_TAIL_RE.match(s, end).end()
                            self._idx = tail_end
                            time_raw = s[end:tail_end]
                            time_part = time_raw.rstrip()
                            trivia.comment_ws = time_raw[len(time_part) :]
                            if not time_part:
                                return date_item
                            dt2 = parse_rfc3339(raw + time_part)
                            assert isinstance(dt2, datetime.datetime)
                            return DateTime(
                                dt2.year,
                                dt2.month,
                                dt2.day,
                                dt2.hour,
                                dt2.minute,
                                dt2.second,
                                dt2.microsecond,
                                dt2.tzinfo,
                                trivia,
                                raw + time_part,
                            )
                        except ValueError:
                            raise self.parse_error(InvalidDateError) from None
                    if m.group("time"):
                        try:
                            tm = parse_rfc3339(raw)
                            assert isinstance(tm, datetime.time)
                            return Time(
                                tm.hour,
                                tm.minute,
                                tm.second,
                                tm.microsecond,
                                tm.tzinfo,
                                trivia,
                                raw,
                            )
                        except ValueError:
                            raise self.parse_error(InvalidTimeError) from None

            item = self._parse_number(raw, trivia)
            if item is not None:
                return item
            raise self.parse_error(InvalidNumberError)

        if c in "+-" or (
            c in "in"
            and s[idx : idx + 3] in ("inf", "nan")
            and (idx + 3 >= n or s[idx + 3] in _NUM_STOP)
        ):
            end = _NUM_TOKEN_RE.match(s, idx).end()
            self._idx = end
            raw = s[idx:end]
            if (
                c in "+-"
                and len(raw) > 1
                and raw[1:].isdigit()
                and (len(raw) == 2 or raw[1] != "0")
                and raw.isascii()
            ):
                try:
                    ival = int(raw)
                except ValueError:
                    raise self.parse_error(InvalidNumberError) from None
                return _fast_int(ival, _new_trivia(), raw)
            if (
                c in "+-"
                and len(raw) > 2
                and "." in raw
                and "_" not in raw
                and raw[1] != "."
                and (raw[1] != "0" or raw[2] == ".")
                and raw[-1] != "."
                and "e" not in raw
                and "E" not in raw
            ):
                try:
                    return _fast_float(float(raw), _new_trivia(), raw)
                except ValueError:
                    pass
            item = self._parse_number(raw, _new_trivia())
            if item is not None:
                return item
            raise self.parse_error(InvalidNumberError)

        raise self.parse_error(UnexpectedCharError, c)

    def _parse_true(self) -> Bool:
        return self._parse_bool(BoolType.TRUE)

    def _parse_false(self) -> Bool:
        return self._parse_bool(BoolType.FALSE)

    def _parse_bool(self, style: BoolType) -> Bool:
        saved = self._idx
        try:
            for ch in style._value_:
                self.consume(ch, min=1, max=1)
            return _fast_bool(style is BoolType.TRUE, _new_trivia())
        except Exception:
            self._idx = saved
            raise

    def _parse_nested(self, parse_fn: Callable[[], Item]) -> Item:
        self._nesting_depth += 1
        if self._nesting_depth > self.MAX_NESTING_DEPTH:
            self._nesting_depth -= 1
            raise self.parse_error(
                ParseError,
                f"TOML value nested more than {self.MAX_NESTING_DEPTH} levels deep",
            )
        try:
            return parse_fn()
        finally:
            self._nesting_depth -= 1

    def _parse_array(self) -> Array:
        depth = self._nesting_depth + 1
        if depth > self.MAX_NESTING_DEPTH:
            raise self.parse_error(
                ParseError,
                f"TOML value nested more than {self.MAX_NESTING_DEPTH} levels deep",
            )
        self._nesting_depth = depth
        try:
            return self._parse_array_inner()
        finally:
            self._nesting_depth = depth - 1

    def _parse_array_inner(self) -> Array:
        s = self._s
        n = self._n
        arr_start = self._idx
        idx = arr_start + 1
        if idx >= n:
            self._idx = n
            raise self.parse_error(UnexpectedEofError)
        self._idx = idx

        elems: list[Item] = []
        append = elems.append
        prev_value = False
        while True:
            idx = self._idx
            if idx < n and s[idx] <= " ":
                if s[idx] == " " and (idx + 1 >= n or s[idx + 1] > " "):
                    ws_end = idx + 1
                    self._idx = ws_end
                    if ws_end < n and s[ws_end] == "#":
                        cws, comment, trail = self._parse_comment_trail(parse_trail=False)
                        append(Comment(_new_trivia(" ", cws, comment, trail)))
                        continue
                    append(_WS_SPACE)
                    idx = ws_end
                else:
                    ws_end = _WS_RE.match(s, idx).end()
                    if ws_end > idx:
                        self._idx = ws_end
                        indent = s[idx:ws_end]
                        if "\n" in indent or "\r" in indent:
                            append(_fast_ws(indent))
                            continue
                        if ws_end < n and s[ws_end] == "#":
                            cws, comment, trail = self._parse_comment_trail(parse_trail=False)
                            append(Comment(_new_trivia(indent, cws, comment, trail)))
                            continue
                        append(_fast_ws(indent))
                        idx = ws_end

            if idx >= n:
                raise self.parse_error(UnexpectedCharError, _EOF)
            c = s[idx]
            if c == "#":
                cws, comment, trail = self._parse_comment_trail(parse_trail=False)
                append(Comment(_new_trivia("", cws, comment, trail)))
                continue
            if not prev_value and c != "]":
                while True:
                    append(self._parse_value())
                    cur = self._idx
                    if cur < n:
                        nc = s[cur]
                        if nc == "]":
                            self._idx = cur + 1
                            return Array._from_parsed(elems, _new_trivia(), s[arr_start : cur + 1])
                        if nc == "," and cur + 1 < n:
                            nc2 = s[cur + 1]
                            if nc2 == " " and cur + 2 < n:
                                nc3 = s[cur + 2]
                                if nc3 > " " and nc3 != "#" and nc3 != "]" and nc3 != ",":
                                    append(_WS_COMMA)
                                    append(_WS_SPACE)
                                    self._idx = cur + 2
                                    continue
                            elif nc2 > " " and nc2 != "#" and nc2 != "]" and nc2 != ",":
                                append(_WS_COMMA)
                                self._idx = cur + 1
                                continue
                    prev_value = True
                    break
                continue
            if prev_value and c == ",":
                if idx + 1 >= n:
                    self._idx = n
                    raise self.parse_error(UnexpectedEofError)
                self._idx = idx + 1
                if elems[-1]._is_ws:
                    last_ws = elems[-1]
                    elems[-1] = _WS_SPACE_COMMA if last_ws is _WS_SPACE else _fast_ws(last_ws._s + ",")
                else:
                    append(_WS_COMMA)
                prev_value = False
                continue
            if c == "]":
                self._idx = idx + 1
                break
            raise self.parse_error(UnexpectedCharError, c)

        try:
            return Array._from_parsed(elems, _new_trivia(), s[arr_start : self._idx])
        except ValueError:
            pass
        raise self.parse_error(ParseError, "Failed to parse array")

    def _parse_inline_table(self) -> InlineTable:
        depth = self._nesting_depth + 1
        if depth > self.MAX_NESTING_DEPTH:
            raise self.parse_error(
                ParseError,
                f"TOML value nested more than {self.MAX_NESTING_DEPTH} levels deep",
            )
        self._nesting_depth = depth
        try:
            return self._parse_inline_table_inner()
        finally:
            self._nesting_depth = depth - 1

    def _parse_inline_table_inner(
        self,
        _c_new: Any = Container.__new__,
        _it_new: Any = InlineTable.__new__,
        _tr_new: Any = Trivia.__new__,
        _dict_contains: Any = dict.__contains__,
        _dict_setitem: Any = dict.__setitem__,
    ) -> InlineTable:
        s = self._s
        n = self._n
        it_start = self._idx
        idx = it_start + 1
        if idx >= n:
            self._idx = n
            raise self.parse_error(UnexpectedEofError)
        self._idx = idx

        elems = _c_new(Container)
        emap: dict[Key, int | tuple[int, ...]] = {}
        ebody: list[tuple[Key | None, Item]] = []
        elems._map = emap
        elems._body = ebody
        elems._parsed = True
        elems._table_keys = None
        elems._validation_cache = None
        elems._out_of_order_keys = None
        elems._clean_inline = True
        elems._has_aot_or_super = False
        elems._ooo_cache = None

        tr = _tr_new(Trivia)
        tr.indent = ""
        tr.comment_ws = ""
        tr.comment = ""
        tr.trail = "\n"
        itable = _it_new(InlineTable)
        itable._trivia = tr
        itable._value = elems
        itable._new = False
        elems._owner_table = itable

        ebody_append = ebody.append
        has_complex_key = False
        expect_key = True
        while True:
            while True:
                idx = self._idx
                if idx < n and s[idx] <= " ":
                    if s[idx] == " " and (idx + 1 >= n or s[idx + 1] > " "):
                        self._idx = idx + 1
                        ebody_append((None, _WS_SPACE))
                        idx += 1
                    else:
                        ws_end = _WS_RE.match(s, idx).end()
                        if ws_end > idx:
                            self._idx = ws_end
                            ebody_append((None, _fast_ws(s[idx:ws_end])))
                            idx = ws_end
                if idx >= n or s[idx] != "#":
                    break
                cws, comment, trail = self._parse_comment_trail(parse_trail=False)
                cmt = Comment(_new_trivia("", cws, comment, trail))
                cmt._raw_parent = itable
                ebody_append((None, cmt))

            idx = self._idx
            if idx >= n:
                raise self.parse_error(UnexpectedCharError, _EOF)
            c = s[idx]
            if c == "}":
                self._idx = idx + 1
                break
            if expect_key:
                if c == ",":
                    raise self.parse_error(UnexpectedCharError, c)
                while True:
                    key, val = self._parse_key_value_at("", idx, False)
                    if type(key) is SingleKey and not _dict_contains(elems, key.key):
                        val._raw_parent = itable
                        emap[key] = len(ebody)
                        ebody_append((key, val))
                        k_str = key.key
                        dval = val._value if (val._is_bool or val._is_inline_table) else val
                        _dict_setitem(elems, k_str, dval)
                        _dict_setitem(itable, k_str, val)
                    else:
                        has_complex_key = True
                        elems.append(key, val)
                        k0 = key._keys[0]
                        mi = emap[k0]
                        _dict_setitem(itable, k0.key, ebody[mi if type(mi) is int else mi[0]][1])
                    cur = self._idx
                    if cur < n:
                        nc = s[cur]
                        if nc == "}":
                            self._idx = cur + 1
                            if not has_complex_key:
                                itable._raw_src = s[it_start : cur + 1]
                            return itable
                        if nc == "," and cur + 1 < n:
                            nc2 = s[cur + 1]
                            if nc2 == " " and cur + 2 < n:
                                nc3 = s[cur + 2]
                                if nc3 > " " and nc3 != "#" and nc3 != "}" and nc3 != ",":
                                    ebody_append((None, _WS_COMMA))
                                    ebody_append((None, _WS_SPACE))
                                    idx = cur + 2
                                    self._idx = idx
                                    continue
                            elif nc2 > " " and nc2 != "#" and nc2 != "}" and nc2 != ",":
                                ebody_append((None, _WS_COMMA))
                                idx = cur + 1
                                self._idx = idx
                                continue
                    expect_key = False
                    break
                continue
            if c != ",":
                raise self.parse_error(UnexpectedCharError, c)
            ebody_append((None, _WS_COMMA))
            if idx + 1 >= n:
                self._idx = n
                raise self.parse_error(UnexpectedEofError)
            self._idx = idx + 1
            expect_key = True

        if not has_complex_key:
            itable._raw_src = s[it_start : self._idx]
        return itable

    def _parse_number(self, raw: str, trivia: Trivia) -> Item | None:
        full_raw = raw
        sign = ""
        if raw and (raw[0] == "+" or raw[0] == "-"):
            sign = raw[0]
            raw = raw[1:]

        if len(raw) > 1 and (
            (
                raw[0] == "0"
                and not raw.startswith(("0.", "0o", "0x", "0b", "0e", "0E"))
            )
            or (sign and raw[0] == ".")
        ):
            return None

        base = 10
        if raw.startswith(("0b", "0o", "0x")):
            if sign:
                return None
            p2 = raw[1]
            if p2 == "b":
                base = 2
                u_re = _UNDERSCORE_BIN_RE
            elif p2 == "o":
                base = 8
                u_re = _UNDERSCORE_OCT_RE
            else:
                base = 16
                u_re = _UNDERSCORE_HEX_RE
        else:
            u_re = _UNDERSCORE_DEC_RE

        if "_" in raw:
            clean = u_re.sub("", raw).lower()
            if "_" in clean:
                return None
        else:
            clean = raw.lower()

        if clean in ("inf", "nan") and raw != clean:
            return None

        if clean.endswith(".") or (
            base != 16 and "e" in clean and clean.split("e", 1)[0].endswith(".")
        ):
            return None

        if base == 10 and ("." in clean or "e" in clean or clean in ("inf", "nan")):
            try:
                return _fast_float(float(sign + clean), trivia, full_raw)
            except ValueError:
                return None

        try:
            return _fast_int(int(sign + clean, base), trivia, full_raw)
        except ValueError:
            return None

    def _parse_literal_string(self) -> String:
        return self._parse_string(StringType.SLL)

    def _parse_basic_string(self) -> String:
        return self._parse_string(StringType.SLB)

    def _parse_escaped_char(self, multiline: bool) -> str:
        s = self._s
        n = self._n
        idx = self._idx
        if idx >= n:
            raise self.parse_error(UnexpectedEofError)
        c = s[idx]
        if multiline and c in _WS:
            has_nl = False
            while idx < n and s[idx] in _WS:
                if s[idx] == "\n" or s[idx] == "\r":
                    has_nl = True
                idx += 1
                if idx >= n:
                    self._idx = n
                    raise self.parse_error(UnexpectedEofError)
            self._idx = idx
            if not has_nl:
                raise self.parse_error(InvalidCharInStringError, s[idx])
            return ""

        if c in _escaped:
            res = _escaped[c]
            if idx + 1 >= n:
                self._idx = n
                raise self.parse_error(UnexpectedEofError)
            self._idx = idx + 1
            return res

        if c == "u" or c == "U":
            chars = 8 if c == "U" else 4
            end_u = idx + 1 + chars
            if end_u >= n:
                # Match original _peek_unicode + UnexpectedUnicodeError
                raise self.parse_error(InvalidUnicodeValueError)
            hexs = s[idx + 1 : end_u]
            if len(hexs) == chars and _HEX_CHARS.issuperset(hexs):
                codepoint = int(hexs, 16)
                if not (0xD800 <= codepoint <= 0xDFFF):
                    try:
                        ch = chr(codepoint)
                    except (ValueError, OverflowError):
                        pass
                    else:
                        self._idx = end_u
                        return ch
            raise self.parse_error(InvalidUnicodeValueError)

        if c == "x":
            end_x = idx + 3
            if end_x < n:
                hexs = s[idx + 1 : end_x]
                if len(hexs) == 2 and _HEX_CHARS.issuperset(hexs):
                    self._idx = end_x
                    return chr(int(hexs, 16))
            raise self.parse_error(InvalidUnicodeValueError)

        raise self.parse_error(InvalidCharInStringError, c)

    def _parse_string(self, delim: StringType) -> String:
        s = self._s
        n = self._n
        idx = self._idx
        unit = delim._value_[0]
        if idx >= n or s[idx] != unit:
            raise self.parse_error(
                InternalParserError,
                f"Invalid character for string type {delim}",
            )

        idx += 1
        if idx >= n:
            self._idx = n
            raise self.parse_error(UnexpectedEofError)

        # Check for empty string (`""` / `''`) or triple-quote (`"""` / `'''`)
        if s[idx] == unit:
            if idx + 1 >= n or s[idx + 1] != unit:
                self._idx = idx + 1
                return _fast_string(delim, "", "", _new_trivia(), s[idx - 1 : idx + 1])
            # Consume third quote; EOF right after `"""` is an error
            idx += 2
            if idx >= n:
                self._idx = n
                raise self.parse_error(UnexpectedEofError)
            delim = delim.toggle()
            return self._parse_multiline_string(delim, unit, idx)

        # Single-line basic string fast path (`"..."`)
        if delim is StringType.SLB:
            end = s.find('"', idx)
            if end != -1:
                raw = s[idx:end]
                if "\\" not in raw:
                    if raw.isprintable():
                        self._idx = end + 1
                        return _fast_string(StringType.SLB, raw, raw, _new_trivia(), s[idx - 1 : end + 1])
                    for off, ch in enumerate(raw):
                        o = ord(ch)
                        if o == CHR_DEL or (o <= CTRL_CHAR_LIMIT and o != CTRL_I):
                            self._idx = idx + off
                            raise self.parse_error(InvalidControlChar, o, "strings")
                    self._idx = end + 1
                    return _fast_string(StringType.SLB, raw, raw, _new_trivia(), s[idx - 1 : end + 1])
            # Escaped or unclosed SLB string
            orig_start = idx
            chunks: list[str] = []
            self._idx = idx
            while True:
                idx = self._idx
                if idx >= n:
                    raise self.parse_error(UnexpectedEofError)
                m = _SLB_CHUNK_RE.match(s, idx)
                if m is not None:
                    cend = m.end()
                    chunks.append(s[idx:cend])
                    idx = cend
                    self._idx = idx
                    if idx >= n:
                        raise self.parse_error(UnexpectedEofError)
                ch = s[idx]
                if ch == '"':
                    original = s[orig_start:idx]
                    self._idx = idx + 1
                    return _fast_string(StringType.SLB, "".join(chunks), original, _new_trivia())
                if ch == "\\":
                    if idx + 1 >= n:
                        self._idx = n
                        raise self.parse_error(UnexpectedEofError)
                    self._idx = idx + 1
                    chunks.append(self._parse_escaped_char(False))
                    continue
                o = ord(ch)
                raise self.parse_error(InvalidControlChar, o, "strings")

        # Single-line literal string (`'...'`)
        end = s.find("'", idx)
        if end != -1:
            raw = s[idx:end]
            if raw.isprintable():
                self._idx = end + 1
                return _fast_string(StringType.SLL, raw, raw, _new_trivia(), s[idx - 1 : end + 1])
            for off, ch in enumerate(raw):
                o = ord(ch)
                if o == CHR_DEL or (o <= CTRL_CHAR_LIMIT and o != CTRL_I):
                    self._idx = idx + off
                    raise self.parse_error(InvalidControlChar, o, "strings")
            self._idx = end + 1
            return _fast_string(StringType.SLL, raw, raw, _new_trivia(), s[idx - 1 : end + 1])
        # Unclosed SLL: check if control char appears before EOF!
        for pos in range(idx, n):
            o = ord(s[pos])
            if o == CHR_DEL or (o <= CTRL_CHAR_LIMIT and o != CTRL_I):
                self._idx = pos
                raise self.parse_error(InvalidControlChar, o, "strings")
        self._idx = n
        raise self.parse_error(UnexpectedEofError)

    def _parse_multiline_string(self, delim: StringType, unit: str, idx: int) -> String:
        s = self._s
        n = self._n
        orig_start = idx
        # Trim optional immediate newline (`\n` or `\r\n`) after opening triple-quote
        if s[idx] == "\n":
            idx += 1
            if idx >= n:
                self._idx = n
                raise self.parse_error(UnexpectedEofError)
        elif s[idx : idx + 2] == "\r\n":
            idx += 2
            if idx >= n:
                self._idx = n
                raise self.parse_error(UnexpectedEofError)

        is_basic = delim is StringType.MLB
        chunk_re = _MLB_CHUNK_RE if is_basic else _MLL_CHUNK_RE
        chunks: list[str] = []
        self._idx = idx
        while True:
            idx = self._idx
            if idx >= n:
                raise self.parse_error(UnexpectedEofError)
            m = chunk_re.match(s, idx)
            if m is not None:
                cend = m.end()
                chunks.append(s[idx:cend])
                idx = cend
                self._idx = idx
                if idx >= n:
                    raise self.parse_error(UnexpectedEofError)
            ch = s[idx]
            if ch == unit:
                q_end = idx + 1
                while q_end < n and s[q_end] == unit:
                    q_end += 1
                q_len = q_end - idx
                if q_len < 3:
                    chunks.append(s[idx:q_end])
                    self._idx = q_end
                    continue
                original = s[orig_start:idx]
                self._idx = q_end
                if q_len == 3:
                    return _fast_string(delim, "".join(chunks), original, _new_trivia())
                if q_len >= 6:
                    raise self.parse_error(InvalidCharInStringError, unit)
                extra = s[idx : q_end - 3]
                chunks.append(extra)
                original += extra
                return _fast_string(delim, "".join(chunks), original, _new_trivia())
            if is_basic and ch == "\\":
                if idx + 1 >= n:
                    self._idx = n
                    raise self.parse_error(UnexpectedEofError)
                self._idx = idx + 1
                chunks.append(self._parse_escaped_char(True))
                continue
            if ch == "\r":
                if idx + 1 >= n or s[idx + 1] != "\n":
                    self._idx = idx + 1 if idx + 1 <= n else n
                    raise self.parse_error(InvalidControlChar, CTRL_M, "strings")
                chunks.append("\r\n")
                if idx + 2 >= n:
                    self._idx = n
                    raise self.parse_error(UnexpectedEofError)
                self._idx = idx + 2
                continue
            o = ord(ch)
            raise self.parse_error(InvalidControlChar, o, "strings")

    def _parse_table(
        self, parent_name: Key | None = None, parent: Table | None = None
    ) -> tuple[Key, Table | AoT]:
        s = self._s
        n = self._n
        idx = self._idx
        if idx >= n or s[idx] != "[":
            raise self.parse_error(
                InternalParserError, "_parse_table() called on non-bracket character."
            )

        header_start = self._marker
        indent = s[header_start:idx]
        pc = self._peek_cache
        if pc is not None and pc[0] == idx:
            _, is_aot, key, idx = pc
            self._peek_cache = None
            self._idx = idx
        else:
            idx += 1
            if idx >= n:
                self._idx = n
                raise self.parse_error(UnexpectedEofError)

            is_aot = False
            if s[idx] == "[":
                idx += 1
                if idx >= n:
                    self._idx = n
                    raise self.parse_error(UnexpectedEofError)
                is_aot = True

            self._idx = idx
            try:
                key = self._parse_key()
            except EmptyKeyError:
                raise self.parse_error(EmptyTableNameError) from None

            idx = self._idx
        if idx >= n:
            raise self.parse_error(UnexpectedEofError)
        if s[idx] != "]":
            raise self.parse_error(UnexpectedCharError, s[idx])

        key.sep = ""
        full_key = key
        all_parts = key._keys
        for part in all_parts:
            if part.t is KeyType.Bare and " " in part.key.strip():
                raise self.parse_error(
                    ParseError, f'Invalid table name "{full_key.as_string()}"'
                )

        parent_len = len(parent_name._keys) if parent_name is not None else 0
        missing_table = len(all_parts) > parent_len + 1
        name_parts = all_parts[parent_len:]

        idx += 1  # Skip closing bracket
        if is_aot:
            if idx >= n:
                self._idx = n
                raise self.parse_error(UnexpectedEofError)
            if s[idx] != "]":
                self._idx = idx
                raise self.parse_error(UnexpectedCharError, s[idx])
            idx += 1
        self._idx = idx

        cws, comment, trail = self._parse_comment_trail()

        values = Container(True)
        if len(name_parts) > 1:
            if missing_table:
                table = _fast_table(
                    Container(True),
                    _new_trivia("", cws, comment, trail),
                    is_aot and name_parts[0] in self._aot_stack,
                    is_super_table=True,
                    name=name_parts[0].key,
                )
            else:
                table = _fast_table(
                    Container(True),
                    _new_trivia(indent, cws, comment, trail),
                    is_aot,
                    name=name_parts[0].key,
                    display_name=full_key._original,
                    is_super_table=False,
                )
            result: Table | AoT = table
            ret_key: Key = name_parts[0]
            last_i = len(name_parts) - 2
            for i, _name in enumerate(name_parts[1:]):
                if _name in table._value._map:
                    child = table[_name]
                else:
                    child = _fast_table(
                        Container(True),
                        _new_trivia(indent, cws, comment, trail),
                        is_aot and i == last_i,
                        is_super_table=i < last_i,
                        name=_name.key,
                        display_name=full_key._original if i == last_i else None,
                    )
                if is_aot and i == last_i:
                    table.raw_append(_name, AoT([child], name=table.name, parsed=True))
                else:
                    table.raw_append(_name, child)
                table = child
                values = table._value
        else:
            table = _fast_table(
                values,
                _new_trivia(indent, cws, comment, trail),
                is_aot,
                name=name_parts[0].key if name_parts else key.key,
                display_name=full_key._original,
                is_super_table=False,
            )
            ret_key = name_parts[0] if name_parts else key
            result = None  # type: ignore[assignment]

        vbody = values._body
        vbody_append = vbody.append
        vmap = values._map
        while self._idx < n:
            parsed = self._parse_item()
            if parsed is not None:
                _key, _val = parsed
                if _key is None:
                    if not self._merge_ws(_val, values):
                        if not _val._is_ws:
                            _val._raw_parent = table
                        vbody_append((None, _val))
                elif type(_key) is SingleKey and not dict.__contains__(values, _key.key):
                    _val._raw_parent = table
                    k_str = _key.key
                    vmap[_key] = len(vbody)
                    vbody_append((_key, _val))
                    if _val._is_bool:
                        bv = _val._value
                        dict.__setitem__(values, k_str, bv)
                        dict.__setitem__(table, k_str, bv)
                    elif _val._is_inline_table:
                        dict.__setitem__(values, k_str, _val._value)
                        dict.__setitem__(table, k_str, _val)
                    else:
                        dict.__setitem__(values, k_str, _val)
                        dict.__setitem__(table, k_str, _val)
                else:
                    table.raw_append(_key, _val)
            else:
                if self._idx < n and s[self._idx] == "[":
                    _, key_next = self._peek_table()
                    if self._is_child(full_key, key_next):
                        key_next, table_next = self._parse_table(full_key, table)
                        table.raw_append(key_next, table_next)
                        while self._idx < n:
                            _, key_next = self._peek_table()
                            if not self._is_child(full_key, key_next):
                                break
                            key_next, table_next = self._parse_table(full_key, table)
                            table.raw_append(key_next, table_next)
                    break
                else:
                    raise self.parse_error(
                        InternalParserError,
                        "_parse_item() returned None on a non-bracket character.",
                    )

        if values._out_of_order_keys:
            values._validate_out_of_order_table()
        if (
            ("\n" in trail or dict.__len__(values) == 0)
            and (
                parent is None
                or not is_aot
                or (
                    (parent.display_name is None or (" " not in parent.display_name and "\t" not in parent.display_name))
                    and all(" " not in p._original and "\t" not in p._original for p in all_parts)
                )
            )
        ):
            if not values._table_keys:
                table_end = self._marker if self._idx < n else n
                table._raw_src = s[header_start:table_end]
            elif (not values._has_aot_or_super) or (" " not in full_key._original and "\t" not in full_key._original):
                if _subtree_clean(values._body):
                    table_end = self._marker if self._idx < n else n
                    table._raw_src = s[header_start:table_end]
        if result is None:
            result = table
            if is_aot and (not self._aot_stack or full_key != self._aot_stack[-1]):
                result = self._parse_aot(table, full_key)

        return ret_key, result

    def _peek_table(self) -> tuple[bool, Key]:
        saved_idx = self._idx
        pc = self._peek_cache
        if pc is not None and pc[0] == saved_idx:
            return pc[1], pc[2]
        s = self._s
        n = self._n
        saved_marker = self._marker
        try:
            if saved_idx >= n or s[saved_idx] != "[":
                raise self.parse_error(
                    InternalParserError,
                    "_peek_table() entered on non-bracket character",
                )
            idx = saved_idx + 1
            is_aot = False
            if idx < n and s[idx] == "[":
                idx += 1
                is_aot = True
            #Note: if idx >= n in `[` or `[[` at EOF, _parse_table raises UnexpectedEofError, whereas _peek_table raised EmptyTableNameError! Keep exact behavior when idx >= n:
            self._idx = idx
            try:
                key = self._parse_key()
            except EmptyKeyError:
                raise self.parse_error(EmptyTableNameError) from None
            if idx < n:
                self._peek_cache = (saved_idx, is_aot, key, self._idx)
            return is_aot, key
        finally:
            self._idx = saved_idx
            self._marker = saved_marker

    def _parse_aot(self, first: Table, name_first: Key) -> AoT:
        payload: list[Table] = [first]
        self._aot_stack.append(name_first)
        n = self._n
        while self._idx < n:
            is_aot_next, name_next = self._peek_table()
            if is_aot_next and name_next == name_first:
                _, table = self._parse_table(name_first)
                assert isinstance(table, Table)
                payload.append(table)
            else:
                break
        self._aot_stack.pop()
        return AoT(payload, parsed=True)
