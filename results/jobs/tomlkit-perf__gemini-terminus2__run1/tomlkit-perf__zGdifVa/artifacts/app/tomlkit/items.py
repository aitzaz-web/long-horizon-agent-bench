from __future__ import annotations

import abc
import copy
import dataclasses
import inspect
import re
import string

from collections.abc import Callable
from collections.abc import Collection
from collections.abc import Iterable
from collections.abc import Iterator
from collections.abc import Sequence
from datetime import date
from datetime import datetime
from datetime import time
from datetime import timedelta
from datetime import tzinfo
from enum import Enum
from typing import TYPE_CHECKING
from typing import Any
from typing import SupportsIndex
from typing import TypeVar
from typing import overload

from tomlkit._compat import PY38
from tomlkit._compat import decode
from tomlkit._types import _CustomDict
from tomlkit._types import _CustomFloat
from tomlkit._types import _CustomInt
from tomlkit._types import _CustomList
from tomlkit._utils import _BASIC_ESCAPE_TRANS
from tomlkit._utils import CONTROL_CHARS
from tomlkit._utils import _basic_escapes
from tomlkit._utils import escape_string
from tomlkit._utils import validate_comment
from tomlkit.exceptions import ConvertError
from tomlkit.exceptions import InvalidStringError


if TYPE_CHECKING:
    from typing import Protocol

    from tomlkit import container
    from tomlkit.container import OutOfOrderTableProxy

    class Encoder(Protocol):
        def __call__(self, __value: Any, /) -> Item: ...


ItemT = TypeVar("ItemT", bound="Item")
CUSTOM_ENCODERS: list[Encoder] = []
AT = TypeVar("AT", bound="AbstractTable")


@overload
def item(value: bool, _parent: Item | None = ..., _sort_keys: bool = ...) -> Bool: ...  # type: ignore[overload-overlap]


@overload
def item(value: int, _parent: Item | None = ..., _sort_keys: bool = ...) -> Integer: ...


@overload
def item(value: float, _parent: Item | None = ..., _sort_keys: bool = ...) -> Float: ...


@overload
def item(value: str, _parent: Item | None = ..., _sort_keys: bool = ...) -> String: ...


@overload
def item(  # type: ignore[overload-overlap]
    value: datetime, _parent: Item | None = ..., _sort_keys: bool = ...
) -> DateTime: ...


@overload
def item(value: date, _parent: Item | None = ..., _sort_keys: bool = ...) -> Date: ...


@overload
def item(value: time, _parent: Item | None = ..., _sort_keys: bool = ...) -> Time: ...


@overload
def item(
    value: Sequence[dict[str, Any]], _parent: Item | None = ..., _sort_keys: bool = ...
) -> AoT: ...


@overload
def item(
    value: Sequence[Any], _parent: Item | None = ..., _sort_keys: bool = ...
) -> Array: ...


@overload
def item(
    value: dict[str, Any], _parent: Array = ..., _sort_keys: bool = ...
) -> InlineTable: ...


@overload
def item(
    value: dict[str, Any], _parent: Item | None = ..., _sort_keys: bool = ...
) -> Table: ...


@overload
def item(value: ItemT, _parent: Item | None = ..., _sort_keys: bool = ...) -> ItemT: ...


@overload
def item(value: object, _parent: Item | None = ..., _sort_keys: bool = ...) -> Item: ...


_Container_cls: Any = None


def _get_container_cls() -> Any:
    global _Container_cls
    if _Container_cls is None:
        from tomlkit.container import Container

        _Container_cls = Container
    return _Container_cls


def _dict_sort_key(i: tuple[Any, Any]) -> Any:
    return (isinstance(i[1], dict), i[0])


def _dict_only_key(i: tuple[Any, Any]) -> Any:
    return isinstance(i[1], dict)


def _first_key(i: tuple[Any, Any]) -> Any:
    return i[0]


def item(value: Any, _parent: Item | None = None, _sort_keys: bool = False) -> Item:
    """Create a TOML item from a Python object."""
    t = type(value)
    if t is str:
        return _string_from_raw_slb(value)
    if t is int:
        return _fast_int(value, _new_trivia(), str(value))
    if t is bool:
        return _fast_bool(value, _new_trivia())
    if t is float:
        return _fast_float(value, _new_trivia(), str(value))
    if isinstance(value, Item):
        return value
    if t is dict or isinstance(value, dict):
        Container = _get_container_cls()
        is_inline = _parent is not None and (_parent._is_array or _parent._is_inline_table)
        val: Table | InlineTable = (
            InlineTable(Container(), _new_trivia(), False)
            if is_inline
            else Table(Container(), _new_trivia(), False)
        )
        entries = sorted(value.items(), key=_dict_sort_key) if _sort_keys else value.items()
        for k, v in entries:
            val[k] = item(v, _parent=val, _sort_keys=_sort_keys)
        return val
    if t is list or t is tuple or isinstance(value, (list, tuple)):
        Container = _get_container_cls()
        a: AoT | Array
        is_aot = (
            bool(value)
            and (_parent is None or _parent._is_table)
            and all(type(v) is dict or isinstance(v, dict) for v in value)
        )
        if is_aot:
            a = AoT([])
            for v in value:
                table: Table | InlineTable = Table(Container(), _new_trivia(), True)
                entries = (
                    sorted(v.items(), key=_dict_sort_key)
                    if _sort_keys
                    else sorted(v.items(), key=_dict_only_key)
                )
                for k, _v in entries:
                    table[k] = item(_v, _parent=table, _sort_keys=_sort_keys)
                a.append(table)
            return a
        else:
            a = Array([], _new_trivia())
            for v in value:
                if type(v) is dict or isinstance(v, dict):
                    itable = InlineTable(Container(), _new_trivia(), True)
                    entries = sorted(v.items(), key=_first_key) if _sort_keys else v.items()
                    for k, _v in entries:
                        i = item(_v, _parent=itable, _sort_keys=_sort_keys)
                        i._trivia.trail = ""
                        itable[k] = i
                    a.append(itable)
                else:
                    a.append(v)
            return a
    if isinstance(value, bool):
        return _fast_bool(bool(value), _new_trivia())
    elif isinstance(value, int):
        return Integer(value, _new_trivia(), str(value))
    elif isinstance(value, float):
        return Float(value, _new_trivia(), str(value))
    elif isinstance(value, str):
        return String.from_raw(value)
    elif isinstance(value, datetime):
        return DateTime(
            value.year,
            value.month,
            value.day,
            value.hour,
            value.minute,
            value.second,
            value.microsecond,
            value.tzinfo,
            Trivia(),
            _format_datetime(value).replace("+00:00", "Z"),
            fold=value.fold,
        )
    elif isinstance(value, date):
        return Date(value.year, value.month, value.day, Trivia(), value.isoformat())
    elif isinstance(value, time):
        return Time(
            value.hour,
            value.minute,
            value.second,
            value.microsecond,
            value.tzinfo,
            Trivia(),
            _format_time(value),
            fold=value.fold,
        )
    else:
        for encoder in CUSTOM_ENCODERS:
            try:
                # Check if encoder accepts keyword arguments for backward compatibility
                sig = inspect.signature(encoder)
                has_kwargs = any(
                    p.kind == p.VAR_KEYWORD for p in sig.parameters.values()
                )
                first_parameter = next(iter(sig.parameters.values()), None)
                bound_name = (
                    first_parameter.name
                    if first_parameter is not None
                    and first_parameter.kind == inspect.Parameter.POSITIONAL_OR_KEYWORD
                    else None
                )
                context = {"_parent": _parent, "_sort_keys": _sort_keys}
                kwargs = {
                    name: argument
                    for name, argument in context.items()
                    if name != bound_name
                    and (
                        has_kwargs
                        or (
                            name in sig.parameters
                            and sig.parameters[name].kind
                            in (
                                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                                inspect.Parameter.KEYWORD_ONLY,
                            )
                        )
                    )
                }
                rv = encoder(value, **kwargs)
            except ConvertError:
                pass
            else:
                if not isinstance(rv, Item):
                    raise ConvertError(
                        f"Custom encoder is expected to return an instance of Item, got {type(rv)}"
                    )
                return rv

    raise ConvertError(f"Unable to convert an object of {type(value)} to a TOML item")


def _format_time(value: time) -> str:
    # TOML local times carry no offset or timezone (the spec's examples
    # are plain ``07:32:00``); keeping the offset in the rendered raw
    # value would produce a literal this library's own parser rejects.
    # Built from the fields (not ``isoformat``/``replace``) so it stays
    # correct even when called on a ``Time`` from ``Time._new``.
    s = f"{value.hour:02d}:{value.minute:02d}:{value.second:02d}"
    if value.microsecond:
        s += f".{value.microsecond:06d}".rstrip("0")
    return s


def _format_datetime(value: datetime) -> str:
    # TOML offsets are ``HH:MM``, but ``isoformat`` adds seconds for an
    # offset that is not a whole number of minutes (e.g. the LMT offsets
    # ``zoneinfo`` gives for historical dates), which no TOML parser accepts.
    # Such a value is written as the same instant in UTC. The conversion
    # uses a plain ``datetime`` so it does not go back through ``_new``.
    offset = value.utcoffset()
    if offset is None or not offset % timedelta(minutes=1):
        return value.isoformat()
    utc = (
        datetime(
            value.year,
            value.month,
            value.day,
            value.hour,
            value.minute,
            value.second,
            value.microsecond,
        )
        - offset
    )
    return utc.isoformat() + "+00:00"


# A carriage return that is not the CR of a CRLF line ending. Inside a multiline
# string only a raw line feed or a CRLF pair is a valid line ending; a lone CR is
# a control character that a basic string must escape.
_BARE_CR = re.compile(r"\r(?!\n)")

_BARE_KEY_CHARS = frozenset(string.ascii_letters + string.digits + "-_")


class StringType(Enum):
    # Single Line Basic
    SLB = '"'
    # Multi Line Basic
    MLB = '"""'
    # Single Line Literal
    SLL = "'"
    # Multi Line Literal
    MLL = "'''"

    @classmethod
    def select(cls, literal: bool = False, multiline: bool = False) -> StringType:
        if literal:
            return cls.MLL if multiline else cls.SLL
        return cls.MLB if multiline else cls.SLB

    @property
    def escaped_sequences(self) -> Collection[str]:
        return _ESCAPED_SEQUENCES[self]

    @property
    def invalid_sequences(self) -> Collection[str]:
        return _INVALID_SEQUENCES[self]

    @property
    def unit(self) -> str:
        return self._value_[0]

    def is_basic(self) -> bool:
        return self is StringType.SLB or self is StringType.MLB

    def is_literal(self) -> bool:
        return self is StringType.SLL or self is StringType.MLL

    def is_singleline(self) -> bool:
        return self is StringType.SLB or self is StringType.SLL

    def is_multiline(self) -> bool:
        return self is StringType.MLB or self is StringType.MLL

    def toggle(self) -> StringType:
        return _STRING_TOGGLE[self]


_STRING_TOGGLE: dict[StringType, StringType] = {
    StringType.SLB: StringType.MLB,
    StringType.MLB: StringType.SLB,
    StringType.SLL: StringType.MLL,
    StringType.MLL: StringType.SLL,
}
_ESCAPED_IN_BASIC = CONTROL_CHARS | {"\\"}
_FORBIDDEN_IN_LITERAL = CONTROL_CHARS - {"\t"}
_ESCAPED_SEQUENCES: dict[StringType, Collection[str]] = {
    StringType.SLB: _basic_escapes,
    StringType.MLB: (_ESCAPED_IN_BASIC | {'"""'}) - {"\n", "\r"},
    StringType.SLL: (),
    StringType.MLL: (),
}
_TRIPLE_SQUOTE = "'" * 3
_INVALID_SEQUENCES: dict[StringType, Collection[str]] = {
    StringType.SLB: (),
    StringType.MLB: (),
    StringType.SLL: _FORBIDDEN_IN_LITERAL | {"'"},
    StringType.MLL: (_FORBIDDEN_IN_LITERAL | {_TRIPLE_SQUOTE}) - {"\n"},
}


class BoolType(Enum):
    TRUE = "true"
    FALSE = "false"

    def __bool__(self) -> bool:
        return self is BoolType.TRUE

    def __iter__(self) -> Iterator[str]:
        return iter(self._value_)

    def __len__(self) -> int:
        return len(self._value_)


@dataclasses.dataclass(slots=True)
class Trivia:
    """
    Trivia information (aka metadata).
    """

    indent: str = ""
    comment_ws: str = ""
    comment: str = ""
    trail: str = "\n"

    def copy(self) -> Trivia:
        t = Trivia.__new__(Trivia)
        t.indent = self.indent
        t.comment_ws = self.comment_ws
        t.comment = self.comment
        t.trail = self.trail
        return t


def _new_trivia(
    indent: str = "",
    comment_ws: str = "",
    comment: str = "",
    trail: str = "\n",
) -> Trivia:
    t = Trivia.__new__(Trivia)
    t.indent = indent
    t.comment_ws = comment_ws
    t.comment = comment
    t.trail = trail
    return t


class KeyType(Enum):
    """
    The type of a Key.

    Keys can be bare (unquoted), or quoted using basic ("), or literal (')
    quotes following the same escaping rules as single-line StringType.
    """

    Bare = ""
    Basic = '"'
    Literal = "'"


class Key(abc.ABC):
    """Base class for a key"""

    __slots__ = ("_dotted", "_keys", "_original", "key", "sep")
    _is_key: bool = True
    _is_single: bool = False
    sep: str
    _original: str
    _keys: list[SingleKey]
    _dotted: bool
    key: str

    @abc.abstractmethod
    def __hash__(self) -> int:
        pass

    @abc.abstractmethod
    def __eq__(self, __o: object) -> bool:
        pass

    def is_dotted(self) -> bool:
        """If the key is followed by other keys"""
        return self._dotted

    def __iter__(self) -> Iterator[SingleKey]:
        return iter(self._keys)

    def concat(self, other: Key) -> DottedKey:
        """Concatenate keys into a dotted key"""
        keys = self._keys + other._keys
        return DottedKey(keys, sep=self.sep)

    def is_multi(self) -> bool:
        """Check if the key contains multiple keys"""
        return len(self._keys) > 1

    def as_string(self) -> str:
        """The TOML representation"""
        return self._original

    def __str__(self) -> str:
        return self.as_string()

    def __repr__(self) -> str:
        return f"<Key {self.as_string()}>"


class SingleKey(Key):
    """A single key"""

    __slots__ = ("t",)
    _is_single: bool = True

    def __init__(
        self,
        k: str,
        t: KeyType | None = None,
        sep: str | None = None,
        original: str | None = None,
    ) -> None:
        if type(k) is not str and not isinstance(k, str):
            raise TypeError("Keys must be strings")

        if t is None:
            if k and _BARE_KEY_CHARS.issuperset(k):
                t = KeyType.Bare
                if original is None:
                    original = k if type(k) is str else str(k)
            else:
                t = KeyType.Basic
                if original is None:
                    original = '"' + escape_string(k) + '"'
        elif original is None:
            if t is KeyType.Bare:
                original = k if type(k) is str else str(k)
            elif t is KeyType.Basic:
                original = '"' + escape_string(k) + '"'
            else:
                original = "'" + k + "'"

        self.t = t
        self.sep = " = " if sep is None else sep
        self.key = k
        self._original = original
        self._keys = [self]
        self._dotted = False

    def is_multi(self) -> bool:
        return False

    @property
    def delimiter(self) -> str:
        """The delimiter: double quote/single quote/none"""
        return self.t._value_

    def is_bare(self) -> bool:
        """Check if the key is bare"""
        return self.t is KeyType.Bare

    def __hash__(self) -> int:
        return hash(self.key)

    def __eq__(self, other: Any) -> bool:
        ot = type(other)
        if ot is SingleKey:
            return self.key == other.key
        if ot is str:
            return self.key == other
        if isinstance(other, Key):
            return isinstance(other, SingleKey) and self.key == other.key
        return bool(self.key == other)


def _fast_quoted_key(k: str, t: KeyType, sep: str, original: str) -> SingleKey:
    sk = SingleKey.__new__(SingleKey)
    sk.t = t
    sk.sep = sep
    sk.key = k
    sk._original = original
    sk._keys = [sk]
    sk._dotted = False
    return sk


def _fast_bare_key(k: str, sep: str, original: str) -> SingleKey:
    sk = SingleKey.__new__(SingleKey)
    sk.t = KeyType.Bare
    sk.sep = sep
    sk.key = k
    sk._original = original
    sk._keys = [sk]
    sk._dotted = False
    return sk


class DottedKey(Key):
    __slots__ = ()
    def __init__(
        self,
        keys: Iterable[SingleKey],
        sep: str | None = None,
        original: str | None = None,
    ) -> None:
        self._keys = list(keys)
        if original is None:
            original = ".".join(k.as_string() for k in self._keys)

        self.sep = " = " if sep is None else sep
        self._original = original
        self._dotted = False
        self.key = ".".join(k.key for k in self._keys)

    def __hash__(self) -> int:
        return hash(tuple(self._keys))

    def __eq__(self, __o: object) -> bool:
        return isinstance(__o, DottedKey) and self._keys == __o._keys


class Item:
    """
    An item within a TOML document.
    """

    _is_table: bool = False
    _is_aot: bool = False
    _is_ws: bool = False
    _is_comment: bool = False
    _is_null: bool = False
    _is_bool: bool = False
    _is_inline_table: bool = False
    _is_array: bool = False
    _is_string: bool = False
    _is_super_table: bool | None = False
    _raw: str | None = None
    _raw_src: str | None = None
    _raw_parent: Item | None = None

    def __init__(self, trivia: Trivia) -> None:
        self._trivia = trivia

    def _invalidate_raw(self) -> None:
        p: Item | None = self
        while p is not None:
            p._raw_src = None
            p = p._raw_parent

    @property
    def trivia(self) -> Trivia:
        """The trivia information associated with this item"""
        if self._raw_src is not None or self._raw_parent is not None:
            self._invalidate_raw()
        if self._is_comment:
            self._raw = None
        return self._trivia

    @property
    def discriminant(self) -> int:
        raise NotImplementedError()

    def as_string(self) -> str:
        """The TOML representation"""
        raise NotImplementedError()

    @property
    def value(self) -> Any:
        return self

    def unwrap(self) -> Any:
        """Returns as pure python object (ppo)"""
        raise NotImplementedError()

    # Helpers

    def comment(self, comment: str) -> Item:
        """Attach a comment to this item"""
        if self._raw_src is not None or self._raw_parent is not None:
            self._invalidate_raw()
        validate_comment(comment)
        if not comment.strip().startswith("#"):
            comment = "# " + comment

        self._trivia.comment_ws = " "
        self._trivia.comment = comment

        return self

    def indent(self, indent: int) -> Item:
        """Indent this item with given number of spaces"""
        if self._raw_src is not None or self._raw_parent is not None:
            self._invalidate_raw()
        if self._is_comment:
            self._raw = None
        if self._trivia.indent.startswith("\n"):
            self._trivia.indent = "\n" + " " * indent
        else:
            self._trivia.indent = " " * indent

        return self

    def is_boolean(self) -> bool:
        return self._is_bool

    def is_table(self) -> bool:
        return self._is_table

    def is_inline_table(self) -> bool:
        return self._is_inline_table

    def is_aot(self) -> bool:
        return self._is_aot

    def _write_to(self, parts: list[str]) -> None:
        parts.append(self.as_string())

    def _getstate(self, protocol: int = 3) -> tuple[object, ...]:
        return (self._trivia,)

    def __reduce__(self) -> tuple[type, tuple[object, ...]]:
        return self.__reduce_ex__(2)

    def __reduce_ex__(self, protocol: int) -> tuple[type, tuple[object, ...]]:  # type: ignore[override]
        return self.__class__, self._getstate(protocol)


def _fast_ws(s: str) -> Whitespace:
    w = Whitespace.__new__(Whitespace)
    w._s = s
    w._fixed = False
    return w


class Whitespace(Item):
    """A whitespace literal."""

    _is_ws: bool = True

    def __init__(self, s: str, fixed: bool = False) -> None:
        self._s = s
        self._fixed = fixed

    @property
    def s(self) -> str:
        return self._s

    @property
    def value(self) -> str:
        """The wrapped string of the whitespace"""
        return self._s

    @property
    def trivia(self) -> Trivia:
        raise RuntimeError("Called trivia on a Whitespace variant.")

    @property
    def discriminant(self) -> int:
        return 0

    def is_fixed(self) -> bool:
        """If the whitespace is fixed, it can't be merged or discarded from the output."""
        return self._fixed

    def as_string(self) -> str:
        return self._s

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} {self._s!r}>"

    def _getstate(self, protocol: int = 3) -> tuple[str, bool]:
        return self._s, self._fixed


class Comment(Item):
    """A comment literal."""

    _is_comment: bool = True

    @property
    def discriminant(self) -> int:
        return 1

    def as_string(self) -> str:
        t = self._trivia
        c = t.comment
        if type(c) is str:
            return f"{t.indent}{c}{t.trail}"
        return f"{t.indent}{decode(c)}{t.trail}"

    def __str__(self) -> str:
        return f"{self._trivia.indent}{decode(self._trivia.comment)}"


class Integer(Item, _CustomInt):
    """
    An integer literal.
    """

    def __new__(cls, value: int, trivia: Trivia, raw: str) -> Integer:
        return int.__new__(cls, value)

    def __init__(self, value: int, trivia: Trivia, raw: str) -> None:
        self._trivia = trivia
        self._original = value
        self._raw = raw
        self._sign = bool(raw and raw[0] in "+-" and len(raw) > 1 and raw[1:].isdigit())

    def _write_to(self, parts: list[str]) -> None:
        parts.append(self._raw)

    def unwrap(self) -> int:
        return self._original

    __int__ = unwrap

    def __hash__(self) -> int:
        return hash(self.unwrap())

    @property
    def discriminant(self) -> int:
        return 2

    @property
    def value(self) -> int:
        """The wrapped integer value"""
        return self

    def as_string(self) -> str:
        return self._raw

    def _new(self, result: int) -> Integer:
        raw = str(result)
        if self._sign and result >= 0:
            raw = f"+{raw}"

        return Integer(result, self._trivia.copy(), raw)

    def _getstate(self, protocol: int = 3) -> tuple[int, Trivia, str]:
        return int(self), self._trivia, self._raw

    # int methods — explicit typed wrappers
    def __abs__(self) -> Integer:
        return self._new(int.__abs__(self))

    def __add__(self, other: object) -> Integer:
        result = int.__add__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __and__(self, other: object) -> Integer:
        result = int.__and__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __ceil__(self) -> Integer:
        return self._new(int.__ceil__(self))

    __eq__ = int.__eq__

    def __floor__(self) -> Integer:
        return self._new(int.__floor__(self))

    def __floordiv__(self, other: object) -> Integer:
        result = int.__floordiv__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __invert__(self) -> Integer:
        return self._new(int.__invert__(self))

    __le__ = int.__le__

    def __lshift__(self, other: object) -> Integer:
        result = int.__lshift__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    __lt__ = int.__lt__

    def __mod__(self, other: object) -> Integer:
        result = int.__mod__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __mul__(self, other: object) -> Integer:
        result = int.__mul__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __neg__(self) -> Integer:
        return self._new(int.__neg__(self))

    def __or__(self, other: object) -> Integer:
        result = int.__or__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __pos__(self) -> Integer:
        return self._new(int.__pos__(self))

    def __pow__(self, other: int, mod: int | None = None) -> Integer:  # type: ignore[override]
        result = (
            int.__pow__(self, other) if mod is None else int.__pow__(self, other, mod)
        )
        return self._new(result)

    def __radd__(self, other: object) -> Integer:
        result = int.__radd__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __rand__(self, other: object) -> Integer:
        result = int.__rand__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __rfloordiv__(self, other: object) -> Integer:
        result = int.__rfloordiv__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __rlshift__(self, other: object) -> Integer:
        result = int.__rlshift__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __rmod__(self, other: object) -> Integer:
        result = int.__rmod__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __rmul__(self, other: object) -> Integer:
        result = int.__rmul__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __ror__(self, other: object) -> Integer:
        result = int.__ror__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __round__(self, ndigits: int = 0) -> Integer:  # type: ignore[override]
        return self._new(int.__round__(self, ndigits))

    def __rpow__(self, other: int, mod: int | None = None) -> Integer:  # type: ignore[misc]
        result = (
            int.__rpow__(self, other) if mod is None else int.__rpow__(self, other, mod)
        )
        return self._new(result)

    def __rrshift__(self, other: object) -> Integer:
        result = int.__rrshift__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __rshift__(self, other: object) -> Integer:
        result = int.__rshift__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __rxor__(self, other: object) -> Integer:
        result = int.__rxor__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __sub__(self, other: object) -> Integer:
        result = int.__sub__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __rsub__(self, other: object) -> Integer:
        result = int.__rsub__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __trunc__(self) -> Integer:
        return self._new(int.__trunc__(self))

    def __xor__(self, other: object) -> Integer:
        result = int.__xor__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __rtruediv__(self, other: object) -> Float:
        result = int.__rtruediv__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return Float._new(self, result)  # type: ignore[arg-type]

    def __truediv__(self, other: object) -> Float:
        result = int.__truediv__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return Float._new(self, result)  # type: ignore[arg-type]


def _fast_int(value: int, trivia: Trivia, raw: str) -> Integer:
    obj = int.__new__(Integer, value)
    obj._trivia = trivia
    obj._original = value
    obj._raw = raw
    obj._sign = value < 0 or (bool(raw) and raw[0] == "+")
    return obj


class Float(Item, _CustomFloat):
    """A float literal."""

    def __new__(cls, value: float, trivia: Trivia, raw: str) -> Float:
        return float.__new__(cls, value)

    def __init__(self, value: float, trivia: Trivia, raw: str) -> None:
        self._trivia = trivia
        self._original = value
        self._raw = raw
        self._sign = bool(len(raw) > 1 and raw[0] in "+-" and "\n" not in raw)

    def _write_to(self, parts: list[str]) -> None:
        parts.append(self._raw)

    def unwrap(self) -> float:
        return self._original

    __float__ = unwrap

    def __hash__(self) -> int:
        return hash(self.unwrap())

    @property
    def discriminant(self) -> int:
        return 3

    @property
    def value(self) -> float:
        """The wrapped float value"""
        return self

    def as_string(self) -> str:
        return self._raw

    def _new(self, result: float) -> Float:
        raw = str(result)

        # -0.0 >= 0 is True, but str(-0.0) already carries its sign.
        if self._sign and result >= 0 and not raw.startswith("-"):
            raw = f"+{raw}"

        return Float(result, self._trivia.copy(), raw)

    def _getstate(self, protocol: int = 3) -> tuple[float, Trivia, str]:
        return float(self), self._trivia, self._raw

    # float methods — explicit typed wrappers
    def __abs__(self) -> Float:
        return self._new(float.__abs__(self))

    def __add__(self, other: object) -> Float:
        result = float.__add__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    __eq__ = float.__eq__

    def __floordiv__(self, other: object) -> Float:
        result = float.__floordiv__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    __le__ = float.__le__
    __lt__ = float.__lt__

    def __mod__(self, other: object) -> Float:
        result = float.__mod__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __mul__(self, other: object) -> Float:
        result = float.__mul__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __neg__(self) -> Float:
        return self._new(float.__neg__(self))

    def __pos__(self) -> Float:
        return self._new(float.__pos__(self))

    def __pow__(self, other: object, mod: None = None) -> Float:
        result = float.__pow__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[no-any-return]
        return self._new(result)

    def __radd__(self, other: object) -> Float:
        result = float.__radd__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __rfloordiv__(self, other: object) -> Float:
        result = float.__rfloordiv__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __rmod__(self, other: object) -> Float:
        result = float.__rmod__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __rmul__(self, other: object) -> Float:
        result = float.__rmul__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    @overload
    def __round__(self, ndigits: None = None) -> Integer: ...

    @overload
    def __round__(self, ndigits: SupportsIndex) -> Float: ...

    def __round__(self, ndigits: SupportsIndex | None = None) -> Integer | Float:
        if ndigits is None:
            return Integer._new(self, float.__round__(self))  # type: ignore[arg-type]
        return self._new(float.__round__(self, ndigits))

    def __rpow__(self, other: object, mod: None = None) -> Float:
        result = float.__rpow__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[no-any-return]
        return self._new(result)

    def __rtruediv__(self, other: object) -> Float:
        result = float.__rtruediv__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __truediv__(self, other: object) -> Float:
        result = float.__truediv__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __sub__(self, other: object) -> Float:
        result = float.__sub__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    def __rsub__(self, other: object) -> Float:
        result = float.__rsub__(self, other)  # type: ignore[operator]
        if result is NotImplemented:
            return result  # type: ignore[return-value]
        return self._new(result)

    __trunc__ = float.__trunc__
    __ceil__ = float.__ceil__
    __floor__ = float.__floor__


def _fast_float(value: float, trivia: Trivia, raw: str) -> Float:
    obj = float.__new__(Float, value)
    obj._trivia = trivia
    obj._original = value
    obj._raw = raw
    obj._sign = len(raw) > 1 and raw[0] in "+-"
    return obj


class Bool(Item):
    """A boolean literal."""

    _is_bool: bool = True

    def __init__(self, t: int | BoolType, trivia: Trivia) -> None:
        self._trivia = trivia
        bv = bool(t)
        self._value = bv
        self._raw = "true" if bv else "false"

    def unwrap(self) -> bool:
        return self._value

    @property
    def discriminant(self) -> int:
        return 4

    @property
    def value(self) -> bool:
        """The wrapped boolean value"""
        return self._value

    def as_string(self) -> str:
        return "true" if self._value else "false"

    def _write_to(self, parts: list[str]) -> None:
        parts.append("true" if self._value else "false")

    def _getstate(self, protocol: int = 3) -> tuple[bool, Trivia]:
        return self._value, self._trivia

    def __bool__(self) -> bool:
        return self._value

    __nonzero__ = __bool__

    def __eq__(self, other: object) -> bool:
        if isinstance(other, Bool):
            other = other.value

        if not isinstance(other, bool):
            return NotImplemented

        return other == self._value

    def __hash__(self) -> int:
        return hash(self._value)

    def __repr__(self) -> str:
        return repr(self._value)


def _fast_bool(val: bool, trivia: Trivia) -> Bool:
    b = Bool.__new__(Bool)
    b._trivia = trivia
    b._value = val
    b._raw = "true" if val else "false"
    return b


class DateTime(Item, datetime):
    """A datetime literal."""

    def __new__(
        cls,
        year: int,
        month: int,
        day: int,
        hour: int,
        minute: int,
        second: int,
        microsecond: int,
        tzinfo: tzinfo | None,
        trivia: Trivia | None = None,
        raw: str | None = None,
        fold: int = 0,
        **kwargs: object,
    ) -> DateTime:
        return datetime.__new__(
            cls,
            year,
            month,
            day,
            hour,
            minute,
            second,
            microsecond,
            tzinfo=tzinfo,
            fold=fold,
        )

    def __init__(
        self,
        year: int,
        month: int,
        day: int,
        hour: int,
        minute: int,
        second: int,
        microsecond: int,
        tzinfo: tzinfo | None,
        trivia: Trivia | None = None,
        raw: str | None = None,
        fold: int = 0,
        **kwargs: object,
    ) -> None:
        super().__init__(trivia or Trivia())

        self._raw = raw or _format_datetime(self)

    def unwrap(self) -> datetime:
        (
            year,
            month,
            day,
            hour,
            minute,
            second,
            microsecond,
            tzinfo,
            _,
            _,
        ) = self._getstate()
        return datetime(
            year, month, day, hour, minute, second, microsecond, tzinfo, fold=self.fold
        )

    @property
    def discriminant(self) -> int:
        return 5

    @property
    def value(self) -> datetime:
        return self

    def as_string(self) -> str:
        return self._raw

    def __add__(self, other: timedelta) -> DateTime:
        if PY38:
            result = datetime(
                self.year,
                self.month,
                self.day,
                self.hour,
                self.minute,
                self.second,
                self.microsecond,
                self.tzinfo,
            ).__add__(other)
        else:
            result = super().__add__(other)

        return self._new(result)

    @overload  # type: ignore[override]
    def __sub__(self, other: timedelta) -> DateTime: ...

    @overload
    def __sub__(self, other: datetime) -> timedelta: ...

    def __sub__(self, other: timedelta | datetime) -> DateTime | timedelta:
        if PY38:
            result = datetime(
                self.year,
                self.month,
                self.day,
                self.hour,
                self.minute,
                self.second,
                self.microsecond,
                self.tzinfo,
                fold=self.fold,
            ).__sub__(other)
        else:
            result = super().__sub__(other)  # type: ignore[operator]

        if isinstance(result, datetime):
            result = self._new(result)

        return result

    def replace(self, *args: object, **kwargs: object) -> DateTime:
        return self._new(super().replace(*args, **kwargs))  # type: ignore[arg-type]

    def astimezone(self, tz: tzinfo | None = None) -> DateTime:
        result = super().astimezone(tz)
        if PY38:
            return result
        return self._new(result)

    def _new(self, result: datetime) -> DateTime:
        raw = _format_datetime(result)

        return DateTime(
            result.year,
            result.month,
            result.day,
            result.hour,
            result.minute,
            result.second,
            result.microsecond,
            result.tzinfo,
            self._trivia.copy(),
            raw,
            fold=result.fold,
        )

    def _getstate(
        self, protocol: int = 3
    ) -> tuple[int, int, int, int, int, int, int, tzinfo | None, Trivia, str]:
        return (
            self.year,
            self.month,
            self.day,
            self.hour,
            self.minute,
            self.second,
            self.microsecond,
            self.tzinfo,
            self._trivia,
            self._raw,
        )


class Date(Item, date):
    """
    A date literal.
    """

    def __new__(
        cls,
        year: int,
        month: int,
        day: int,
        trivia: Trivia | None = None,
        raw: str = "",
    ) -> Date:
        return date.__new__(cls, year, month, day)

    def __init__(
        self,
        year: int,
        month: int,
        day: int,
        trivia: Trivia | None = None,
        raw: str = "",
    ) -> None:
        super().__init__(trivia or Trivia())

        self._raw = raw

    def unwrap(self) -> date:
        (year, month, day, _, _) = self._getstate()
        return date(year, month, day)

    @property
    def discriminant(self) -> int:
        return 6

    @property
    def value(self) -> date:
        return self

    def as_string(self) -> str:
        return self._raw

    def __add__(self, other: timedelta) -> Date:
        if PY38:
            result = date(self.year, self.month, self.day).__add__(other)
        else:
            result = super().__add__(other)

        return self._new(result)

    @overload  # type: ignore[override]
    def __sub__(self, other: timedelta) -> Date: ...

    @overload
    def __sub__(self, other: date) -> timedelta: ...

    def __sub__(self, other: timedelta | date) -> Date | timedelta:
        if PY38:
            result = date(self.year, self.month, self.day).__sub__(other)
        else:
            result = super().__sub__(other)  # type: ignore[operator]

        if isinstance(result, date):
            result = self._new(result)

        return result

    def replace(self, *args: object, **kwargs: object) -> Date:
        return self._new(super().replace(*args, **kwargs))  # type: ignore[arg-type]

    def _new(self, result: date) -> Date:
        raw = result.isoformat()

        return Date(result.year, result.month, result.day, self._trivia.copy(), raw)

    def _getstate(self, protocol: int = 3) -> tuple[int, int, int, Trivia, str]:
        return (self.year, self.month, self.day, self._trivia, self._raw)


class Time(Item, time):
    """
    A time literal.
    """

    def __new__(
        cls,
        hour: int,
        minute: int,
        second: int,
        microsecond: int,
        tzinfo: tzinfo | None,
        trivia: Trivia | None = None,
        raw: str = "",
        fold: int = 0,
    ) -> Time:
        return time.__new__(cls, hour, minute, second, microsecond, tzinfo, fold=fold)

    def __init__(
        self,
        hour: int,
        minute: int,
        second: int,
        microsecond: int,
        tzinfo: tzinfo | None,
        trivia: Trivia | None = None,
        raw: str = "",
        fold: int = 0,
    ) -> None:
        super().__init__(trivia or Trivia())

        self._raw = raw

    def unwrap(self) -> time:
        (hour, minute, second, microsecond, tzinfo, _, _) = self._getstate()
        return time(hour, minute, second, microsecond, tzinfo, fold=self.fold)

    @property
    def discriminant(self) -> int:
        return 7

    @property
    def value(self) -> time:
        return self

    def as_string(self) -> str:
        return self._raw

    def replace(self, *args: object, **kwargs: object) -> Time:
        return self._new(super().replace(*args, **kwargs))  # type: ignore[arg-type]

    def _new(self, result: time) -> Time:
        raw = _format_time(result)

        return Time(
            result.hour,
            result.minute,
            result.second,
            result.microsecond,
            result.tzinfo,
            self._trivia.copy(),
            raw,
            fold=result.fold,
        )

    def _getstate(
        self, protocol: int = 3
    ) -> tuple[int, int, int, int, tzinfo | None, Trivia, str]:
        return (
            self.hour,
            self.minute,
            self.second,
            self.microsecond,
            self.tzinfo,
            self._trivia,
            self._raw,
        )


class _ArrayItemGroup:
    __slots__ = ("comma", "comment", "indent", "value")

    def __init__(
        self,
        value: Item | None = None,
        indent: Whitespace | None = None,
        comma: Whitespace | None = None,
        comment: Comment | None = None,
    ) -> None:
        self.value = value
        self.indent = indent
        self.comma = comma
        self.comment = comment

    def __iter__(self) -> Iterator[Item]:
        return (
            x
            for x in (self.indent, self.value, self.comma, self.comment)
            if x is not None
        )

    def __repr__(self) -> str:
        return repr(tuple(self))

    def is_whitespace(self) -> bool:
        return self.value is None and self.comment is None

    def __bool__(self) -> bool:
        return not (
            self.indent is None
            and self.value is None
            and self.comma is None
            and self.comment is None
        )


class Array(Item, _CustomList):  # type: ignore[type-arg]
    """An array literal"""

    _is_array: bool = True

    def __init__(
        self, value: list[Item], trivia: Trivia, multiline: bool = False
    ) -> None:
        self._trivia = trivia
        if value:
            list.__init__(self, [v for v in value if not (v._is_ws or v._is_comment or v._is_null)])
            self._index_map: dict[int, int] = {}
            self._value = self._group_values(value)
            self._multiline = multiline
            self._reindex()
        else:
            list.__init__(self)
            self._index_map = {}
            self._value = []
            self._multiline = multiline

    @classmethod
    def _from_parsed(
        cls,
        value: list[Item],
        trivia: Trivia,
        raw_src: str,
        _grp_new: Any = _ArrayItemGroup.__new__,
    ) -> Array:
        arr = list.__new__(cls)
        arr._trivia = trivia
        arr._multiline = False
        if not value:
            list.__init__(arr)
            arr._index_map = {}
            arr._value = []
            arr._raw_src = raw_src
            return arr
        items_only: list[Item] = []
        items_append = items_only.append
        res_groups: list[_ArrayItemGroup] = []
        groups_append = res_groups.append
        imap: dict[int, int] = {}
        idx_c = 0
        g = _grp_new(_ArrayItemGroup)
        g.value = None
        g.indent = None
        g.comma = None
        g.comment = None
        g_nonempty = False
        start_new_group = False
        for _it in value:
            if _it._is_ws:
                if "," not in _it._s or start_new_group:
                    if g_nonempty:
                        gv = g.value
                        if gv is not None and not gv._is_null:
                            imap[idx_c] = len(res_groups)
                            idx_c += 1
                        groups_append(g)
                    g = _grp_new(_ArrayItemGroup)
                    g.value = None
                    g.indent = _it
                    g.comma = None
                    g.comment = None
                    g_nonempty = True
                    start_new_group = False
                else:
                    if g.value is None:
                        g.value = Null()
                    g.comma = _it
                    g_nonempty = True
            elif _it._is_comment:
                _it._raw_parent = arr
                if g.value is None:
                    g.value = Null()
                g.comment = _it
                g_nonempty = True
                start_new_group = True
            else:
                _it._raw_parent = arr
                if not _it._is_null:
                    items_append(_it)
                if g.value is None:
                    g.value = _it
                    g_nonempty = True
                else:
                    gv = g.value
                    if not gv._is_null:
                        imap[idx_c] = len(res_groups)
                        idx_c += 1
                    groups_append(g)
                    g = _grp_new(_ArrayItemGroup)
                    g.value = _it
                    g.indent = None
                    g.comma = None
                    g.comment = None
                    g_nonempty = True
        if g_nonempty:
            gv = g.value
            if gv is not None and not gv._is_null:
                imap[idx_c] = len(res_groups)
            groups_append(g)
        list.__init__(arr, items_only)
        arr._value = res_groups
        arr._index_map = imap
        if not value[-1]._is_comment:
            arr._raw_src = raw_src
        return arr

    def _group_values(self, value: list[Item]) -> list[_ArrayItemGroup]:
        groups: list[_ArrayItemGroup] = []
        this_group = _ArrayItemGroup()
        start_new_group = False
        for _it in value:
            if _it._is_ws:
                if "," not in _it._s or start_new_group:
                    groups.append(this_group)
                    this_group = _ArrayItemGroup(indent=_it)
                    start_new_group = False
                else:
                    if this_group.value is None:
                        this_group.value = Null()
                    this_group.comma = _it
            elif _it._is_comment:
                if this_group.value is None:
                    this_group.value = Null()
                this_group.comment = _it
                start_new_group = True
            elif this_group.value is None:
                this_group.value = _it
            else:
                groups.append(this_group)
                this_group = _ArrayItemGroup(value=_it)
        groups.append(this_group)
        return [g for g in groups if g]

    def unwrap(self) -> list[Any]:
        unwrapped = []
        for v in self:
            if hasattr(v, "unwrap"):
                unwrapped.append(v.unwrap())
            else:
                unwrapped.append(v)
        return unwrapped

    @property
    def discriminant(self) -> int:
        return 8

    @property
    def value(self) -> list[Item]:
        return self

    def _iter_items(self) -> Iterator[Item]:
        for v in self._value:
            yield from v

    def multiline(self, multiline: bool) -> Array:
        if self._raw_src is not None or self._raw_parent is not None:
            self._invalidate_raw()
        """Change the array to display in multiline or not.

        :Example:

        >>> a = item([1, 2, 3])
        >>> print(a.as_string())
        [1, 2, 3]
        >>> print(a.multiline(True).as_string())
        [
            1,
            2,
            3,
        ]
        """
        if self._raw_src is not None or self._raw_parent is not None:
            self._invalidate_raw()
        self._multiline = multiline

        return self

    def _write_to(self, parts: list[str]) -> None:
        if self._raw_src is not None:
            parts.append(self._raw_src)
            return
        groups = self._value
        append = parts.append
        if not groups:
            append("[]")
            return
        if not self._multiline:
            append("[")
            last_is_comment = False
            for g in groups:
                if g.indent is not None:
                    append(g.indent._s)
                    last_is_comment = False
                gv = g.value
                if gv is not None:
                    gr = gv._raw or gv._raw_src
                    if gr is not None and not gv._is_comment:
                        append(gr)
                        last_is_comment = False
                    else:
                        gv._write_to(parts)
                        last_is_comment = gv._is_comment
                if g.comma is not None:
                    append(g.comma._s)
                    last_is_comment = False
                if g.comment is not None:
                    append(g.comment.as_string())
                    last_is_comment = True
            if last_is_comment:
                append("\n")
                append(self._trivia.indent)
            append("]")
            return

        prefix = self._trivia.indent + "    "
        append("[\n")
        for g in groups:
            gv = g.value
            if gv is not None:
                append(prefix)
                gv._write_to(parts)
                if not gv._is_null:
                    append(",")
                if g.comment is not None:
                    append(g.comment.as_string())
                append("\n")
        append(self._trivia.indent)
        append("]")

    def as_string(self) -> str:
        if self._raw_src is not None:
            return self._raw_src
        if not self._value:
            return "[]"
        parts: list[str] = []
        self._write_to(parts)
        return "".join(parts)

    def _reindex(self) -> None:
        imap = self._index_map
        imap.clear()
        index = 0
        for i, v in enumerate(self._value):
            gv = v.value
            if gv is None or gv._is_null:
                continue
            imap[index] = i
            index += 1

    def _inv_arr(self) -> None:
        if self._raw_src is not None or self._raw_parent is not None:
            self._invalidate_raw()

    def add_line(
        self,
        *items: Any,
        indent: str = "    ",
        comment: str | None = None,
        add_comma: bool = True,
        newline: bool = True,
    ) -> None:
        """Add multiple items in a line to control the format precisely.
        When add_comma is True, only accept actual values and
        ", " will be added between values automatically.

        :Example:

        >>> a = array()
        >>> a.add_line(1, 2, 3)
        >>> a.add_line(4, 5, 6)
        >>> a.add_line(indent="")
        >>> print(a.as_string())
        [
            1, 2, 3,
            4, 5, 6,
        ]
        """
        if comment:
            validate_comment(comment)
        self._inv_arr()
        new_values: list[Item] = []
        first_indent = f"\n{indent}" if newline else indent
        if first_indent:
            new_values.append(Whitespace(first_indent))
        whitespace = ""
        data_values = []
        for i, el in enumerate(items):
            it = item(el, _parent=self)
            if isinstance(it, Comment) or (add_comma and isinstance(el, Whitespace)):
                raise ValueError(f"item type {type(it)} is not allowed in add_line")
            if not isinstance(it, Whitespace):
                if whitespace:
                    new_values.append(Whitespace(whitespace))
                    whitespace = ""
                new_values.append(it)
                data_values.append(it.value)
                if add_comma:
                    new_values.append(Whitespace(","))
                    if i != len(items) - 1:
                        new_values.append(Whitespace(" "))
            elif "," not in it.s:
                whitespace += it.s
            else:
                new_values.append(it)
        if whitespace:
            new_values.append(Whitespace(whitespace))
        if comment:
            indent = " " if items else ""
            new_values.append(
                Comment(Trivia(indent=indent, comment=f"# {comment}", trail=""))
            )
        list.extend(self, data_values)
        if len(self._value) > 0:
            last_item = self._value[-1]
            last_value_item = next(
                (
                    v
                    for v in self._value[::-1]
                    if v.value is not None and not isinstance(v.value, Null)
                ),
                None,
            )
            if last_value_item is not None:
                last_value_item.comma = Whitespace(",")
            if last_item.is_whitespace():
                self._value[-1:-1] = self._group_values(new_values)
            else:
                self._value.extend(self._group_values(new_values))
        else:
            self._value.extend(self._group_values(new_values))
        self._reindex()

    def clear(self) -> None:
        """Clear the array."""
        list.clear(self)
        self._index_map.clear()
        self._value.clear()

    def sort(
        self, *, key: Callable[[Any], Any] | None = None, reverse: bool = False
    ) -> None:
        """Sort the array while preserving its formatting."""
        for index, value in enumerate(sorted(self, key=key, reverse=reverse)):
            self[index] = value

    def __len__(self) -> int:
        return list.__len__(self)

    def item(self, index: int) -> Item:
        return list.__getitem__(self, index)  # type: ignore[no-any-return]

    def __getitem__(self, key: int | slice) -> Any:  # type: ignore[override]
        return list.__getitem__(self, key)

    def __setitem__(self, key: int | slice, value: Any) -> None:  # type: ignore[override]
        self._inv_arr()
        if isinstance(key, slice):
            raise ValueError("slice assignment is not supported")
        it = item(value, _parent=self)
        list.__setitem__(self, key, it)
        if key < 0:
            key += len(self)
        self._value[self._index_map[key]].value = it

    def insert(self, pos: int, value: Any) -> None:  # type: ignore[override]
        self._inv_arr()
        it = item(value, _parent=self)
        length = len(self)
        if not isinstance(it, (Comment, Whitespace)):
            list.insert(self, pos, it)
        if pos < 0:
            pos += length
            if pos < 0:
                pos = 0

        idx = 0  # insert position of the self._value list
        default_indent = " "
        if pos < length:
            try:
                idx = self._index_map[pos]
            except KeyError as e:
                raise IndexError("list index out of range") from e
        else:
            idx = len(self._value)
            if idx >= 1 and self._value[idx - 1].is_whitespace():
                # The last item is a pure whitespace(\n ), insert before it
                idx -= 1
                _indent = self._value[idx].indent
                if _indent is not None and "\n" in _indent.s:
                    default_indent = "\n    "
        indent: Whitespace | None = None
        comma: Whitespace | None = Whitespace(",") if pos < length else None
        if idx < len(self._value) and not self._value[idx].is_whitespace():
            # Prefer to copy the indentation from the item after
            indent = self._value[idx].indent
        if idx > 0:
            last_item = self._value[idx - 1]
            if indent is None:
                indent = last_item.indent
            if not isinstance(last_item.value, Null) and "\n" in default_indent:
                # Copy the comma from the last item if 1) it contains a value and
                # 2) the array is multiline
                comma = last_item.comma
            comma_in_indent = indent is not None and "," in indent.s
            if (
                last_item.comma is None
                and not isinstance(last_item.value, Null)
                and not comma_in_indent
            ):
                # Add comma to the last item to separate it from the following
                # items, unless the new item's indent already starts with a
                # comma (comma-first style).
                last_item.comma = Whitespace(",")
        if indent is not None and "," in indent.s:
            # Comma-first style: the item that will follow the new one brings
            # its own leading comma, so the new item must not add a trailing
            # comma of its own.
            comma = None
        if indent is None and (idx > 0 or "\n" in default_indent):
            # apply default indent if it isn't the first item or the array is multiline.
            indent = Whitespace(default_indent)
        new_item = _ArrayItemGroup(value=it, indent=indent, comma=comma)
        self._value.insert(idx, new_item)
        if (
            pos >= length
            and len(self._index_map) == length
            and not isinstance(it, (Comment, Whitespace, Null))
        ):
            self._index_map[length] = idx
        else:
            self._reindex()

    def __delitem__(self, key: int | slice) -> None:  # type: ignore[override]
        self._inv_arr()
        length = len(self)
        list.__delitem__(self, key)

        if isinstance(key, slice):
            indices_to_remove = list(range(*key.indices(length)))
        else:
            indices_to_remove = [length + key if key < 0 else key]
        for i in sorted(indices_to_remove, reverse=True):
            try:
                idx = self._index_map[i]
            except KeyError as e:
                if not isinstance(key, slice):
                    raise IndexError("list index out of range") from e
            else:
                group_rm = self._value[idx]
                del self._value[idx]
                if (
                    idx == 0
                    and len(self._value) > 0
                    and (ind := self._value[idx].indent)
                    and "\n" not in ind.s
                ):
                    # Remove the indentation of the first item if not newline
                    self._value[idx].indent = None
                comma_in_indent = (
                    group_rm.indent is not None and "," in group_rm.indent.s
                )
                comma_in_comma = group_rm.comma is not None and "," in group_rm.comma.s
                if comma_in_indent and comma_in_comma:
                    # Removed group had both commas. Add one to the next group.
                    group = self._value[idx] if len(self._value) > idx else None
                    if group is not None:
                        if group.indent is None:
                            group.indent = Whitespace(",")
                        elif "," not in group.indent.s:
                            # Insert the comma after the newline
                            try:
                                newline_index = group.indent.s.index("\n")
                                group.indent = _fast_ws(
                                    group.indent.s[: newline_index + 1]
                                    + ","
                                    + group.indent.s[newline_index + 1 :]
                                )
                            except ValueError:
                                group.indent = _fast_ws("," + group.indent.s)
                elif not comma_in_indent and not comma_in_comma:
                    # Removed group had no commas. Remove the next comma found.
                    for j in range(idx, len(self._value)):
                        group = self._value[j]
                        if group.indent is not None and "," in group.indent.s:
                            group.indent = _fast_ws(group.indent.s.replace(",", "", 1))
                            break
                if group_rm.indent is not None and "\n" in group_rm.indent.s:
                    # Restore the removed group's newline onto the next group
                    # if the next group does not have a newline.
                    # i.e. the two were on the same line
                    group = self._value[idx] if len(self._value) > idx else None
                    if group is not None and (
                        group.indent is None or "\n" not in group.indent.s
                    ):
                        group.indent = group_rm.indent

        if len(self._value) > 0:
            v = self._value[-1]
            if not v.is_whitespace():
                # remove the comma of the last item
                v.comma = None

        self._reindex()

    def _getstate(self, protocol: int = 3) -> tuple[list[Item], Trivia, bool]:
        return list(self._iter_items()), self._trivia, self._multiline


class AbstractTable(Item, _CustomDict):  # type: ignore[type-arg]
    """Common behaviour of both :class:`Table` and :class:`InlineTable`"""

    def __init__(self, value: container.Container, trivia: Trivia):
        self._trivia = trivia

        self._value = value
        value._owner_table = self

        if value._body:
            for k, v in value._body:
                if k is not None:
                    dict.__setitem__(self, k.key, v)

    def unwrap(self) -> dict[str, Any]:
        # Delegate to the inner container's unwrap, which walks its _body
        # directly instead of re-resolving every key through items()/__getitem__
        # (which rebuilds a SingleKey, and an OutOfOrderTableProxy for
        # out-of-order keys, per key just to throw it away).
        return self._value.unwrap()

    @property
    def value(self) -> container.Container:
        return self._value

    @overload
    def append(self: AT, key: None, value: Comment | Whitespace) -> AT: ...

    @overload
    def append(self: AT, key: Key | str, value: Any) -> AT: ...

    def append(self: AT, key: Key | str | None, value: Any) -> AT:
        raise NotImplementedError

    @overload
    def add(self: AT, key: Comment | Whitespace) -> AT: ...

    @overload
    def add(self: AT, key: Key | str, value: Any = ...) -> AT: ...

    def add(
        self: AT, key: Key | str | Comment | Whitespace, value: Any | None = None
    ) -> AT:
        if value is None:
            if not isinstance(key, (Comment, Whitespace)):
                msg = "Non comment/whitespace items must have an associated key"
                raise ValueError(msg)

            return self.append(None, key)

        if isinstance(key, (Comment, Whitespace)):
            raise ValueError("Comment/Whitespace keys must not have a value")

        return self.append(key, value)

    def remove(self: AT, key: Key | str) -> AT:
        self._value.remove(key)

        if isinstance(key, Key):
            key = key.key

        if key is not None:
            dict.__delitem__(self, key)

        return self

    def item(self, key: Key | str) -> Item | OutOfOrderTableProxy:
        return self._value.item(key)

    def setdefault(self, key: Key | str, default: Any) -> Any:  # type: ignore[override]
        super().setdefault(key, default)
        return self[key]

    def __str__(self) -> str:
        return str(self.value)

    def copy(self: AT) -> AT:
        return copy.copy(self)

    def __repr__(self) -> str:
        return repr(self.value)

    def __iter__(self) -> Iterator[str]:
        return iter(self._value)

    def __len__(self) -> int:
        return len(self._value)

    def __delitem__(self, key: Key | str) -> None:
        self.remove(key)

    def __getitem__(self, key: Key | str) -> Any:
        return self._value[key]

    def __contains__(self, key: object) -> bool:
        # Native membership test. The inherited ``MutableMapping.__contains__``
        # resolves the value via ``__getitem__`` (``self._value[key]``) -- and
        # builds a ``NonExistentKey`` on every absent key -- only to discard it.
        # Delegate straight to the inner container instead: its ``__contains__``
        # answers from ``_map`` while still building the ``OutOfOrderTableProxy``
        # for an out-of-order entry, so validation runs exactly as before.
        return key in self._value

    def __setitem__(self, key: Key | str, value: Any) -> None:
        if self._raw_src is not None or self._raw_parent is not None:
            self._invalidate_raw()
        if not isinstance(value, Item):
            value = self._value._item_for_key(key, value, parent=self)

        is_replace = key in self
        self._value[key] = value

        if key is not None:
            dict.__setitem__(self, key, value)

        if is_replace or " " not in self._trivia.indent:
            return
        m = re.match("(?s)^[^ ]*([ ]+).*$", self._trivia.indent)
        if not m:
            return

        indent = m.group(1)

        if not isinstance(value, Whitespace):
            m = re.match("(?s)^([^ ]*)(.*)$", value.trivia.indent)
            if not m:
                value.trivia.indent = indent
            else:
                value.trivia.indent = m.group(1) + indent + m.group(2)


class Table(AbstractTable):
    """A table literal."""

    _is_table: bool = True

    def __init__(
        self,
        value: container.Container,
        trivia: Trivia,
        is_aot_element: bool,
        is_super_table: bool | None = None,
        name: str | None = None,
        display_name: str | None = None,
    ) -> None:
        super().__init__(value, trivia)

        self.name = name
        self.display_name = display_name
        self._is_aot_element = is_aot_element
        self._is_super_table = is_super_table

    @property
    def discriminant(self) -> int:
        return 9

    def __copy__(self) -> Table:
        return type(self)(
            self._value.copy(),
            self._trivia.copy(),
            self._is_aot_element,
            self._is_super_table,
            self.name,
            self.display_name,
        )

    def append(self, key: Key | str | None, _item: Any) -> Table:
        """
        Appends a (key, item) to the table.
        """
        if not isinstance(_item, Item):
            _item = item(_item, _parent=self)

        if self._raw_src is not None or self._raw_parent is not None:
            self._invalidate_raw()
        self._value._clean_inline = False
        self._value.append(key, _item)

        if isinstance(key, Key):
            key = next(iter(key)).key
            _item = self._value[key]

        if key is not None:
            dict.__setitem__(self, key, _item)

        m = re.match(r"(?s)^[^ ]*([ ]+).*$", self._trivia.indent)
        if not m:
            return self

        indent = m.group(1)

        # A table split out of order is looked up as an OutOfOrderTableProxy,
        # which has no trivia; its parts keep their own indentation.
        if isinstance(_item, Item) and not isinstance(_item, Whitespace):
            m = re.match("(?s)^([^ ]*)(.*)$", _item.trivia.indent)
            if not m:
                _item.trivia.indent = indent
            else:
                _item.trivia.indent = m.group(1) + indent + m.group(2)

        return self

    def raw_append(self, key: Key | str | None, _item: Any) -> Table:
        v = self._value
        if (
            type(key) is SingleKey
            and isinstance(_item, Item)
            and v._parsed
            and not dict.__contains__(v, key.key)
        ):
            k_str = key.key
            _item._raw_parent = self
            if _item._is_table:
                if _item.name is None:
                    _item.name = k_str
                if v._table_keys is None:
                    v._table_keys = [key]
                else:
                    v._table_keys.append(key)
                if _item._value._has_aot_or_super:
                    v._mark_has_aot()
                dval: Any = _item._value
            elif _item._is_aot:
                if _item.name is None:
                    _item.name = k_str
                if v._table_keys is None:
                    v._table_keys = [key]
                else:
                    v._table_keys.append(key)
                v._mark_has_aot()
                dval = [t._value for t in _item._body]
            elif _item._is_inline_table:
                dval = _item._value
            elif _item._is_bool:
                bval = _item._value
                v._map[key] = len(v._body)
                v._body.append((key, _item))
                dict.__setitem__(v, k_str, bval)
                dict.__setitem__(self, k_str, bval)
                return self
            else:
                dval = _item
            v._map[key] = len(v._body)
            v._body.append((key, _item))
            dict.__setitem__(v, k_str, dval)
            dict.__setitem__(self, k_str, _item)
            return self
        if key is None and isinstance(_item, Item):
            if not _item._is_ws:
                _item._raw_parent = self
            v._body.append((None, _item))
            return self
        if not isinstance(_item, Item):
            _item = item(_item)

        _item._raw_parent = self
        v.append(key, _item, validate=False)

        if isinstance(key, Key):
            key = key._keys[0].key
            _item = v[key]

        if key is not None:
            dict.__setitem__(self, key, _item)

        return self

    def is_aot_element(self) -> bool:
        """True if the table is the direct child of an AOT element."""
        return self._is_aot_element

    def is_super_table(self) -> bool:
        """A super table is the intermediate parent of a nested table as in [a.b.c].
        If true, it won't appear in the TOML representation."""
        if self._is_super_table is not None:
            return self._is_super_table
        _map = self._value._map
        if not _map:
            return False
        body = self._value._body
        for real_key, index in _map.items():
            if type(index) is tuple or real_key._dotted:
                return False
            child = body[index][1]
            if not (child._is_table or child._is_aot):
                return False
        return True

    def as_string(self) -> str:
        return self._value.as_string()

    # Helpers

    def indent(self, indent: int) -> Table:
        """Indent the table with given number of spaces."""
        super().indent(indent)

        m = re.match("(?s)^[^ ]*([ ]+).*$", self._trivia.indent)
        if not m:
            indent_str = ""
        else:
            indent_str = m.group(1)

        for _, item in self._value.body:
            if not isinstance(item, Whitespace):
                item.trivia.indent = indent_str + item.trivia.indent

        return self

    def invalidate_display_name(self) -> None:
        """Call ``invalidate_display_name`` on the contained tables"""
        if self._raw_src is not None or self._raw_parent is not None:
            self._invalidate_raw()
        self.display_name = None

        for _, child in self._value._body:
            if child._is_table or child._is_aot:
                child.invalidate_display_name()

    def _getstate(
        self, protocol: int = 3
    ) -> tuple[container.Container, Trivia, bool, bool | None, str | None, str | None]:
        return (
            self._value,
            self._trivia,
            self._is_aot_element,
            self._is_super_table,
            self.name,
            self.display_name,
        )


class InlineTable(AbstractTable):
    """An inline table literal."""

    _is_inline_table: bool = True

    def __init__(
        self, value: container.Container, trivia: Trivia, new: bool = False
    ) -> None:
        super().__init__(value, trivia)

        self._new = new

    @property
    def discriminant(self) -> int:
        return 10

    def append(self, key: Key | str | None, _item: Any) -> InlineTable:
        """
        Appends a (key, item) to the table.
        """
        if not isinstance(_item, Item):
            _item = item(_item, _parent=self)

        self._validate_child(_item)

        if not isinstance(_item, (Whitespace, Comment)):
            if not _item.trivia.indent and len(self._value) > 0 and not self._new:
                _item.trivia.indent = " "
            if _item.trivia.comment:
                _item.trivia.comment = ""

        if self._raw_src is not None or self._raw_parent is not None:
            self._invalidate_raw()
        self._value._clean_inline = False
        self._value.append(key, _item)

        if isinstance(key, Key):
            key = key.key

        if key is not None:
            dict.__setitem__(self, key, _item)

        return self

    def _validate_child(self, _item: Item) -> None:
        if isinstance(_item, Table):
            raise ValueError("Inline tables cannot contain a table")

    def _write_to(self, parts: list[str]) -> None:
        if self._raw_src is not None:
            parts.append(self._raw_src)
            return
        val = self._value
        body = val._body
        if not body:
            parts.append("{}")
            return
        if val._clean_inline and not self._new:
            append = parts.append
            append("{")
            for k, v in body:
                if k is None:
                    append(v._s if v._is_ws else v.as_string())
                else:
                    vt = v._trivia
                    if vt.indent:
                        append(vt.indent)
                    if k._dotted:
                        if v._is_table:
                            append(", ".join(self._render_dotted(k, v)))
                        else:
                            append(k._original)
                            append(".")
                            append(k.sep)
                            v._write_to(parts)
                    else:
                        vr = v._raw or v._raw_src
                        if vr is not None:
                            append(f"{k._original}{k.sep}{vr}")
                        else:
                            append(k._original)
                            append(k.sep)
                            v._write_to(parts)
                    if vt.comment:
                        append(vt.comment)
                    if vt.trail:
                        append(vt.trail.replace("\n", "") if "\n" in vt.trail else vt.trail)
            append("}")
            return
        parts.append(self.as_string())

    def as_string(self) -> str:
        if self._raw_src is not None:
            return self._raw_src
        val = self._value
        body = val._body
        n = len(body)
        if n == 0:
            return "{}"
        if val._clean_inline and not self._new:
            parts: list[str] = []
            self._write_to(parts)
            return "".join(parts)
        has_explicit_commas = False
        last_item_idx = -1
        last_null_idx = -1
        for _i in range(n):
            _k, _v = body[_i]
            if _k is not None:
                last_item_idx = _i
            elif _v._is_ws and "," in _v._s:
                has_explicit_commas = True
            elif _v._is_null:
                last_null_idx = _i

        buf = "{"
        emitted_key = False
        needs_separator = False
        pending_separator = False
        last_value_end = 1
        last_idx = n - 1
        is_new = self._new
        for i in range(n):
            k, v = body[i]
            if k is None:
                if v._is_ws:
                    vs = v._s
                    if "," in vs:
                        if not emitted_key or (last_null_idx > i and last_item_idx <= i) or pending_separator:
                            buf += vs.replace(",", "", 1)
                            continue
                        pending_separator = True
                    if i == last_idx:
                        if is_new:
                            buf = buf.rstrip(", ")
                        elif not has_explicit_commas or "," in vs:
                            buf = buf.rstrip(",")
                    buf += vs
                    if "," in vs:
                        needs_separator = False
                    continue

                v_string = v.as_string()
                if i == last_idx:
                    if is_new:
                        buf = buf.rstrip(", ")
                    elif not has_explicit_commas or "," in v_string:
                        buf = buf.rstrip(",")
                buf += v_string
                if "," in v_string:
                    needs_separator = False
                continue

            vt = v._trivia
            if has_explicit_commas and needs_separator:
                tail = buf[last_value_end:]
                starts_space = tail.startswith(" ") if tail else vt.indent.startswith(" ")
                separator = "," if starts_space else ", "
                buf = f"{buf[:last_value_end]}{separator}{tail}"
                needs_separator = False

            if k._dotted:
                if v._is_table:
                    rendered = ", ".join(self._render_dotted(k, v))
                else:
                    rendered = f"{k._original}.{k.sep}{v.as_string()}"
            else:
                rendered = f"{k._original}{k.sep}{v.as_string()}"

            if vt.indent:
                buf += vt.indent + rendered
            else:
                buf += rendered
            last_value_end = len(buf)

            trail = vt.trail
            if "\n" in trail:
                trail = trail.replace("\n", "")
            if vt.comment or trail:
                buf += vt.comment + trail

            emitted_key = True
            pending_separator = False
            if has_explicit_commas:
                needs_separator = True
            elif i < last_item_idx:
                buf += ", " if is_new else ","

        return buf + "}"

    def _render_dotted(self, key: Key, table: Table) -> list[str]:
        """Render a table materialized from a dotted key as a list of
        ``prefix.child = value`` strings, recursing into nested dotted
        children."""
        prefix = f"{key.as_string()}.{key.sep}"
        parts = []
        for k, v in table.value.body:
            if k is None:
                continue
            if isinstance(v, Table):
                parts.extend(f"{prefix}{sub}" for sub in self._render_dotted(k, v))
            else:
                trail = v.trivia.trail.replace("\n", "")
                parts.append(
                    f"{prefix}{v.trivia.indent}{k.as_string()}{k.sep}{v.as_string()}"
                    f"{v.trivia.comment_ws}{v.trivia.comment}{trail}"
                )
        if not parts:
            # every key under the prefix was removed, keep it as an empty table
            return [f"{key.as_string()} = {{}}"]
        return parts

    def __setitem__(self, key: Key | str, value: Any) -> None:
        if hasattr(value, "trivia") and value.trivia.comment:
            value.trivia.comment = ""
        if not isinstance(value, Item):
            value = self._value._item_for_key(key, value, parent=self)
        self._validate_child(value)
        if key not in self._value._map:
            self._value._clean_inline = False
        super().__setitem__(key, value)

    def __copy__(self) -> InlineTable:
        return type(self)(self._value.copy(), self._trivia.copy(), self._new)

    def _getstate(self, protocol: int = 3) -> tuple[container.Container, Trivia]:
        return (self._value, self._trivia)


class String(str, Item):
    """A string literal."""

    _is_string: bool = True

    def __new__(
        cls, t: StringType, value: str, original: str, trivia: Trivia
    ) -> String:
        return str.__new__(cls, value)

    def __init__(self, t: StringType, _: str, original: str, trivia: Trivia) -> None:
        self._trivia = trivia
        self._t = t
        d = t._value_
        self._delim: str = d
        self._original = original
        orig = original if type(original) is str else decode(original)
        r = f"{d}{orig}{d}"
        self._repr: str = r
        self._raw = r

    def unwrap(self) -> str:
        return str(self)

    @property
    def discriminant(self) -> int:
        return 11

    @property
    def value(self) -> str:
        return self

    def as_string(self) -> str:
        return self._repr

    def _write_to(self, parts: list[str]) -> None:
        parts.append(self._repr)

    @property
    def type(self) -> StringType:
        return self._t

    def __add__(self, other: str) -> String:
        result = super().__add__(other)
        if isinstance(other, String):
            original = self._original + other._original
        else:
            escaped = self._t.escaped_sequences
            original = self._original + (
                escape_string(other, escaped) if escaped else other
            )

        return self._new(result, original)

    def _new(self, result: str, original: str) -> String:
        return String(self._t, result, original, self._trivia.copy())

    def _getstate(self, protocol: int = 3) -> tuple[StringType, str, str, Trivia]:
        return self._t, str(self), self._original, self._trivia

    @classmethod
    def from_raw(
        cls, value: str, type_: StringType = StringType.SLB, escape: bool = True
    ) -> String:
        if type_ is StringType.SLB and escape and cls is String:
            if type(value) is str:
                return _string_from_raw_slb(value)
            value = decode(value)
            return _string_from_raw_slb(value if type(value) is str else str(value))

        value = decode(value)

        invalid = _INVALID_SEQUENCES[type_]
        if invalid:
            checked = value.replace("\r\n", "\n") if "\r" in value else value
            if any(c in checked for c in invalid):
                raise InvalidStringError(value, invalid, type_._value_)

        string_value = value
        if escape:
            escaped_seqs = _ESCAPED_SEQUENCES[type_]
            if escaped_seqs:
                string_value = escape_string(string_value, escaped_seqs)
            if type_ is StringType.MLB and "\r" in string_value:
                string_value = _BARE_CR.sub(r"\\r", string_value)
            if type_.is_multiline() and string_value[:1] in ("\n", "\r"):
                string_value = "\n" + string_value

        return cls(type_, value, string_value, _new_trivia())


def _string_from_raw_slb(value: str) -> String:
    orig = (
        value
        if ('"' not in value and "\\" not in value and value.isprintable())
        else value.translate(_BASIC_ESCAPE_TRANS)
    )
    obj = str.__new__(String, value)
    obj._trivia = _new_trivia()
    obj._t = StringType.SLB
    obj._delim = '"'
    obj._original = orig
    r = f'"{orig}"'
    obj._repr = r
    obj._raw = r
    return obj


def _fast_string(
    t: StringType, value: str, original: str, trivia: Trivia, raw_repr: str | None = None
) -> String:
    obj = str.__new__(String, value)
    obj._trivia = trivia
    obj._t = t
    d = t._value_
    obj._delim = d
    obj._original = original
    r = raw_repr if raw_repr is not None else f"{d}{original}{d}"
    obj._repr = r
    obj._raw = r
    return obj


def _fast_table(
    value: container.Container,
    trivia: Trivia,
    is_aot_element: bool,
    is_super_table: bool | None = None,
    name: str | None = None,
    display_name: str | None = None,
) -> Table:
    t = Table.__new__(Table)
    t._trivia = trivia
    t._value = value
    value._owner_table = t
    t.name = name
    t.display_name = display_name
    t._is_aot_element = is_aot_element
    t._is_super_table = is_super_table
    return t


def _fast_inline_table(value: container.Container, trivia: Trivia) -> InlineTable:
    it = InlineTable.__new__(InlineTable)
    it._trivia = trivia
    it._value = value
    value._owner_table = it
    it._new = False
    return it


class AoT(Item, _CustomList):  # type: ignore[type-arg]
    """An array of table literal"""

    _is_aot: bool = True

    def __init__(
        self, body: list[Table], name: str | None = None, parsed: bool = False
    ) -> None:
        self.name = name
        self._parsed = parsed
        self._trivia = _new_trivia(trail="")
        if parsed and body and all(t._is_table for t in body):
            b = list(body)
            for _t in b:
                _t._raw_parent = self
            self._body = b
            list.__init__(self, b)
        else:
            self._body = []
            for table in body:
                self.append(table)

    def unwrap(self) -> list[dict[str, Any]]:
        unwrapped = []
        for t in self._body:
            if hasattr(t, "unwrap"):
                unwrapped.append(t.unwrap())
            else:
                unwrapped.append(t)
        return unwrapped

    @property
    def body(self) -> list[Table]:
        return self._body

    @property
    def discriminant(self) -> int:
        return 12

    @property
    def value(self) -> list[dict[str, Any]]:
        return [v.value for v in self._body]

    def __len__(self) -> int:
        return len(self._body)

    @overload  # type: ignore[override]
    def __getitem__(self, key: slice) -> list[Table]: ...

    @overload
    def __getitem__(self, key: int) -> Table: ...

    def __getitem__(self, key: int | slice) -> Table | list[Table]:
        return self._body[key]

    def __setitem__(self, key: slice | int, value: Any) -> None:  # type: ignore[override]
        if self._raw_parent is not None:
            self._invalidate_raw()
        if isinstance(key, slice):
            value = [item(v, _parent=self) for v in value]
        else:
            value = item(value, _parent=self)
        self._body[key] = value
        list.__setitem__(self, key, value)

    def __delitem__(self, key: slice | int) -> None:  # type: ignore[override]
        if self._raw_parent is not None:
            self._invalidate_raw()
        del self._body[key]
        list.__delitem__(self, key)

    def insert(self, index: int, value: dict[str, Any]) -> None:  # type: ignore[override]
        if self._raw_parent is not None:
            self._invalidate_raw()
        value = item(value, _parent=self)
        if not isinstance(value, Table):
            raise ValueError(f"Unsupported insert value type: {type(value)}")
        length = len(self)
        if index < 0:
            index += length
        if index < 0:
            index = 0
        elif index >= length:
            index = length
        m = re.match("(?s)^[^ ]*([ ]+).*$", self._trivia.indent) if " " in self._trivia.indent else None
        if m:
            indent = m.group(1)

            m = re.match("(?s)^([^ ]*)(.*)$", value.trivia.indent)
            if not m:
                value.trivia.indent = indent
            else:
                value.trivia.indent = m.group(1) + indent + m.group(2)
        prev_table = self._body[index - 1] if 0 < index and length else None
        next_table = self._body[index + 1] if index < length - 1 else None
        if not self._parsed:
            if prev_table and "\n" not in value.trivia.indent:
                value.trivia.indent = "\n" + value.trivia.indent
            if next_table and "\n" not in next_table.trivia.indent:
                next_table.trivia.indent = "\n" + next_table.trivia.indent
        self._body.insert(index, value)
        list.insert(self, index, value)

    def invalidate_display_name(self) -> None:
        """Call ``invalidate_display_name`` on the contained tables"""
        if self._raw_parent is not None:
            self._invalidate_raw()
        for child in self._body:
            if hasattr(child, "invalidate_display_name"):
                child.invalidate_display_name()

    def as_string(self) -> str:
        b = ""
        for table in self._body:
            b += table.as_string()

        return b

    def __repr__(self) -> str:
        return f"<AoT {self.value}>"

    def _getstate(self, protocol: int = 3) -> tuple[list[Table], str | None, bool]:
        return self._body, self.name, self._parsed


class Null(Item):
    """A null item."""

    _is_null: bool = True

    def __init__(self) -> None:
        super().__init__(Trivia(trail=""))

    def unwrap(self) -> None:
        return None

    @property
    def discriminant(self) -> int:
        return -1

    @property
    def value(self) -> None:
        return None

    def as_string(self) -> str:
        return ""

    def _getstate(self, protocol: int = 3) -> tuple[()]:
        return ()
