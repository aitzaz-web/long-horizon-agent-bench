from __future__ import annotations

import copy
import math

from collections.abc import Iterator
from typing import TYPE_CHECKING
from typing import Any


if TYPE_CHECKING:
    from typing import Self

from tomlkit._compat import decode
from tomlkit._types import _CustomDict
from tomlkit._utils import merge_dicts
from tomlkit.exceptions import InvalidStringError
from tomlkit.exceptions import KeyAlreadyPresent
from tomlkit.exceptions import NonExistentKey
from tomlkit.exceptions import TOMLKitError
from tomlkit.items import AoT
from tomlkit.items import Comment
from tomlkit.items import Item
from tomlkit.items import Key
from tomlkit.items import Null
from tomlkit.items import SingleKey
from tomlkit.items import String
from tomlkit.items import StringType
from tomlkit.items import Table
from tomlkit.items import Trivia
from tomlkit.items import _new_trivia as _new_trivia_c
from tomlkit.items import Whitespace
from tomlkit.items import item as _item


def _is_empty_aot(item: Item) -> bool:
    return item._is_aot and not item._body


def _emits_header(key: Key, table: Table) -> bool:
    if not table.is_super_table():
        return True
    if key._dotted:
        return False
    for k, v in table._value._body:
        if not (v._is_table or v._is_aot or v._is_ws or v._is_null):
            return True
        if v._is_table and k is not None and k._dotted:
            return True
    return False


def _header_less_aots(
    body: list[tuple[Key | None, Item]], prefix: str = ""
) -> list[tuple[str, AoT]]:
    found: list[tuple[str, AoT]] = []
    for k, v in body:
        if k is None:
            continue
        if v._is_aot:
            if not v._body:
                ks = k._original
                found.append((f"{prefix}.{ks}" if prefix else ks, v))
        elif v._is_table and v._is_super_table is not False and not _emits_header(k, v):
            ks = k._original
            sub = _header_less_aots(v._value._body, f"{prefix}.{ks}" if prefix else ks)
            if sub:
                found.extend(sub)
    return found


def _render_empty_aot(key: str, aot: AoT) -> str:
    t = aot._trivia
    k_s = key if type(key) is str else decode(key)
    c_s = t.comment if type(t.comment) is str else decode(t.comment)
    return f"{t.indent}{k_s} = []{t.comment_ws}{c_s}{t.trail or '\n'}"


def _needs_nl(parts: list[str], start: int) -> bool:
    for i in range(len(parts) - 1, start - 1, -1):
        chunk = parts[i]
        if chunk:
            if chunk[-1] != " ":
                return chunk[-1] != "\n"
            stripped = chunk.rstrip(" ")
            if stripped:
                return stripped[-1] != "\n"
    return False


class Container(_CustomDict):  # type: ignore[type-arg]
    """
    A container for items within a TOMLDocument.

    This class implements the `dict` interface with copy/deepcopy protocol.
    """

    __slots__ = (
        "_body",
        "_clean_inline",
        "_has_aot_or_super",
        "_map",
        "_ooo_cache",
        "_out_of_order_keys",
        "_owner_table",
        "_parsed",
        "_table_keys",
        "_validation_cache",
    )

    def __init__(self, parsed: bool = False) -> None:
        self._map: dict[Key, int | tuple[int, ...]] = {}
        self._body: list[tuple[Key | None, Item]] = []
        self._parsed = parsed
        self._table_keys: list[Key] | None = None
        self._validation_cache: dict[Key, tuple[int, Container]] | None = None
        self._out_of_order_keys: set[Key] | None = None
        self._clean_inline: bool = parsed
        self._owner_table: Any = None
        self._has_aot_or_super: bool = False
        self._ooo_cache: dict[tuple[int, ...], OutOfOrderTableProxy] | None = None

    def _mark_has_aot(self) -> None:
        c: Container | None = self
        while c is not None and not c._has_aot_or_super:
            c._has_aot_or_super = True
            ot = c._owner_table
            if ot is None:
                break
            rp = ot._raw_parent
            c = rp._value if (rp is not None and rp._is_table) else None

    @property
    def body(self) -> list[tuple[Key | None, Item]]:
        if self._ooo_cache is not None:
            self._ooo_cache = None
        return self._body

    def unwrap(self) -> dict[str, Any]:
        """Returns as pure python object (ppo)"""
        unwrapped: dict[str, Any] = {}
        # Resolve each key straight from _map, which already holds the parsed
        # Key objects and their body index, instead of via self.items(): the
        # inherited MutableMapping iteration goes through __getitem__, which
        # rebuilds a SingleKey from the bare string on every key only to throw
        # it away. Out-of-order keys (a tuple index) still go through
        # OutOfOrderTableProxy so their validation (and fragment merge) runs
        # exactly as before. _map is keyed for lookup, not ordered: replacing a
        # value re-inserts its key and moves it last, so take the order from the
        # body index, which is what dumps() and items() follow.
        for key, idx in sorted(
            self._map.items(),
            key=lambda item: item[1][0] if isinstance(item[1], tuple) else item[1],
        ):
            if isinstance(idx, tuple):
                value: Any = OutOfOrderTableProxy(self, idx)
            else:
                value = self._body[idx][1]
            unwrapped[key.key] = value.unwrap() if hasattr(value, "unwrap") else value

        return unwrapped

    @property
    def value(self) -> dict[str, Any]:
        """The wrapped dict value"""
        d: dict[str, Any] = {}
        for k, v in self._body:
            if k is None:
                continue

            key_str = k.key
            val: Any = v.value

            if isinstance(val, Container):
                val = val.value

            if key_str in d:
                merge_dicts(d[key_str], val)
            else:
                d[key_str] = val

        return d

    def parsing(self, parsing: bool) -> None:
        self._parsed = parsing
        if self._validation_cache:
            self._validation_cache.clear()
        if self._ooo_cache is not None:
            self._ooo_cache = None

        for _, v in self._body:
            if v._is_table:
                v._value.parsing(parsing)
            elif v._is_aot:
                for t in v._body:
                    t._value.parsing(parsing)

    def add(self, key: Key | Item | str, item: Any = None) -> Container:
        """
        Adds an item to the current Container.

        :Example:

        >>> # add a key-value pair
        >>> doc.add('key', 'value')
        >>> # add a comment or whitespace or newline
        >>> doc.add(comment('# comment'))
        """
        if item is None:
            if not isinstance(key, (Comment, Whitespace)):
                raise ValueError(
                    "Non comment/whitespace items must have an associated key"
                )

            return self.append(None, key)

        assert not isinstance(key, Item)
        return self.append(key, item)

    def _handle_dotted_key(self, key: Key, value: Item) -> None:
        if value._is_table or value._is_aot:
            raise TOMLKitError("Can't add a table to a dotted key")
        if not self._parsed and self._owner_table is not None:
            self._owner_table._invalidate_raw()
        klist = key._keys
        name = klist[0]
        name._dotted = True
        table = current = Table(Container(True), _new_trivia_c(), False, is_super_table=True)
        if self._owner_table is not None:
            table._raw_parent = self._owner_table
        for _name in klist[1:-1]:
            _name._dotted = True
            new_table = Table(Container(True), _new_trivia_c(), False, is_super_table=True)
            current.raw_append(_name, new_table)
            current = new_table

        last = klist[-1]
        last.sep = key.sep
        current.raw_append(last, value)

        self.append(name, table)

    def _get_last_index_before_table(self) -> int:
        last_index = -1
        for i, (k, v) in enumerate(self._body):
            if v._is_null:
                continue
            if v._is_ws and not v._fixed:
                continue
            if (v._is_table or v._is_aot) and k is not None and not k._dotted:
                break
            if (
                v._is_table
                and k is not None
                and k._dotted
                and self._renders_table_header(v)
            ):
                break
            last_index = i
        return last_index + 1

    def _renders_table_header(self, table: Table) -> bool:
        for k, v in table._value._body:
            if v._is_aot:
                return True
            if v._is_table:
                if k is not None and k._dotted and v.is_super_table():
                    if self._renders_table_header(v):
                        return True
                else:
                    return True
        return False

    def _validate_out_of_order_table(self, key: Key | None = None) -> None:
        if key is None:
            if not self._out_of_order_keys:
                return
            for k in list(self._out_of_order_keys):
                self._validate_out_of_order_table(k)
            return
        current_idx = self._map.get(key)
        if current_idx is None or type(current_idx) is not tuple:
            return
        if self._parsed:
            vc = self._validation_cache
            if vc is None:
                vc = {}
                self._validation_cache = vc
            validated, temp = vc.get(key, (0, None))
            if validated > len(current_idx):
                validated, temp = 0, None
            try:
                temp = OutOfOrderTableProxy.validate(
                    self, current_idx[validated:], temp
                )
            except Exception:
                vc.pop(key, None)
                raise
            vc[key] = (len(current_idx), temp)
            return
        OutOfOrderTableProxy.validate(self, current_idx)

    def append(
        self, key: Key | str | None, item: Any, validate: bool = True
    ) -> Container:
        """Similar to :meth:`add` but both key and value must be given."""
        if key is not None and type(key) is not SingleKey and not isinstance(key, Key):
            key = SingleKey(key)

        if not isinstance(item, Item):
            item = _item(item)

        # Fast path: parsing or fresh container insertion of a unique non-multi key
        if (
            self._parsed
            and key is not None
            and not key.is_multi()
            and not dict.__contains__(self, key.key)
        ):
            if self._owner_table is not None:
                item._raw_parent = self._owner_table
            k_str = key.key
            if item._is_table:
                if item.name is None:
                    item.name = k_str
                if self._table_keys is None:
                    self._table_keys = [key]
                else:
                    self._table_keys.append(key)
                if item._value._has_aot_or_super:
                    self._mark_has_aot()
                dval: Any = item._value
            elif item._is_aot:
                if item.name is None:
                    item.name = k_str
                if self._table_keys is None:
                    self._table_keys = [key]
                else:
                    self._table_keys.append(key)
                self._mark_has_aot()
                dval = [t._value for t in item._body]
            elif item._is_inline_table:
                dval = item._value
            elif item._is_bool:
                dval = item._value
            else:
                dval = item
            self._map[key] = len(self._body)
            if self._owner_table is not None:
                item._raw_parent = self._owner_table
            self._body.append((key, item))
            dict.__setitem__(self, k_str, dval)
            return self

        if key is not None and key.is_multi():
            self._handle_dotted_key(key, item)
            return self

        if (item._is_aot or item._is_table) and item.name is None:
            assert isinstance(key, Key)
            item.name = key.key

        if item._is_table:
            if not self._parsed:
                item.invalidate_display_name()
                if (
                    self._body
                    and not item._trivia.indent
                    and key is not None
                    and not key._dotted
                ):
                    prev = self._previous_item()
                    if not (prev is not None and (prev._is_ws or ends_with_whitespace(prev))):
                        item._trivia.indent = "\n"
        elif item._is_aot and self._body and not self._parsed:
            item.invalidate_display_name()
            if item._body and "\n" not in item._body[0]._trivia.indent:
                prev = self._previous_item()
                if not (prev is not None and (prev._is_ws or ends_with_whitespace(prev))):
                    item._body[0]._trivia.indent = "\n" + item._body[0]._trivia.indent

        if key is not None and key in self:
            current_idx = self._map[key]
            if type(current_idx) is tuple:
                current_body_element = self._body[current_idx[-1]]
            else:
                current_body_element = self._body[current_idx]

            current = current_body_element[1]

            if item._is_table:
                if not (current._is_table or current._is_aot):
                    raise KeyAlreadyPresent(key)

                if item.is_aot_element():
                    if not current._is_aot:
                        self._mark_has_aot(); current = AoT([current, item], parsed=self._parsed)
                        self._replace(key, key, current)
                    else:
                        current.append(item)
                    return self
                elif current._is_aot:
                    if not item.is_aot_element():
                        if item.is_super_table() and len(current._body) > 0:
                            last = current[-1]
                            for k, v in item._value._body:
                                last._value.append(k, v)
                            return self
                        raise KeyAlreadyPresent(key)
                    current.append(item)
                    return self
                elif current.is_super_table():
                    if item.is_super_table():
                        if (
                            key._dotted
                            or (
                                current_body_element[0] is not None
                                and current_body_element[0]._dotted
                            )
                            or (not self._table_keys or self._table_keys[-1] != current_body_element[0])
                        ):
                            if key._dotted and not self._parsed:
                                idx = self._get_last_index_before_table()
                            else:
                                idx = len(self._body)

                            if idx < len(self._body):
                                self._insert_at(idx, key, item)
                            else:
                                self._raw_append(key, item)

                            if validate:
                                self._validate_out_of_order_table(key)

                            return self

                        for k, v in item._value._body:
                            current.append(k, v)

                        return self
                    elif (
                        current_body_element[0] is not None
                        and current_body_element[0]._dotted
                    ):
                        raise TOMLKitError("Redefinition of an existing table")
                    else:
                        self._validate_table_candidate(current, item)
                elif not item.is_super_table():
                    raise KeyAlreadyPresent(key)
                else:
                    self._validate_table_candidate(current, item)
            elif item._is_aot:
                if not current._is_aot:
                    raise KeyAlreadyPresent(key)
                for table in item._body:
                    current.append(table)
                return self
            else:
                raise KeyAlreadyPresent(key)

        if not self._parsed:
            self._clean_inline = False
            if self._ooo_cache is not None:
                self._ooo_cache = None
            if self._owner_table is not None:
                self._owner_table._invalidate_raw()
        is_table = item._is_table or item._is_aot
        if (
            key is not None
            and self._body
            and not self._parsed
            and (not is_table or key._dotted)
        ):
            last_index = self._get_last_index_before_table()

            if last_index < len(self._body):
                after_item = self._body[last_index][1]
                if not (after_item._is_ws or "\n" in after_item._trivia.indent):
                    after_item._trivia.indent = "\n" + after_item._trivia.indent
                return self._insert_at(last_index, key, item)
            else:
                previous_item = self._body[-1][1]
                if previous_item._is_table and previous_item.is_super_table():
                    previous_child = previous_item._value._previous_item()
                    if (
                        previous_child is not None
                        and not previous_child._is_ws
                        and "\n" in previous_item._trivia.trail
                        and "\n" not in previous_child._trivia.trail
                    ):
                        previous_child._trivia.trail += previous_item._trivia.trail
                if not (
                    previous_item._is_ws
                    or ends_with_whitespace(previous_item)
                    or "\n" in previous_item._trivia.trail
                ):
                    previous_item._trivia.trail += "\n"

        self._raw_append(key, item)
        if validate and key is not None and self._out_of_order_keys is not None and key in self._out_of_order_keys:
            self._validate_out_of_order_table(key)
        return self

    def _validate_table_candidate(self, current: Table, candidate: Table) -> None:
        for k, v in candidate.value.body:
            if k is None:
                continue

            if k in current.value._map:
                existing = current.value.item(k)
                if isinstance(existing, (Table, AoT)) != isinstance(v, (Table, AoT)):
                    raise KeyAlreadyPresent(k)
                if k.is_dotted() and not (
                    isinstance(existing, Table) and existing.is_super_table()
                ):
                    raise TOMLKitError("Redefinition of an existing table")
                if isinstance(existing, Table) and isinstance(v, Table):
                    if not existing.is_super_table() and not v.is_super_table():
                        # Both sides are concrete `[table]` definitions of the
                        # same name; the table is declared twice.
                        raise KeyAlreadyPresent(k)
                    # One side is still an implicit/super table, so a duplicate
                    # (if any) is nested deeper - keep checking the subtree.
                    self._validate_table_candidate(existing, v)
                continue

            if not k.is_dotted():
                # Even when the candidate key itself is not dotted, an
                # existing dotted key may already use it as a prefix —
                # e.g.  [a] b.c=1 then [a.b] d=2  (b prefixes b.c).
                for existing_key in current.value._map:
                    if existing_key.is_dotted() and next(iter(existing_key)) == k:
                        raise TOMLKitError("Redefinition of an existing table")
                continue

            head = next(iter(k))
            if head in current.value._map:
                raise TOMLKitError("Redefinition of an existing table")

    def _raw_append(self, key: Key | None, item: Item) -> None:
        if not self._parsed and self._owner_table is not None:
            self._owner_table._invalidate_raw()
        if key is not None:
            current_idx = self._map.get(key)
            if current_idx is not None:
                if type(current_idx) is not tuple:
                    current_idx = (current_idx,)
                current = self._body[current_idx[-1]][1]
                if not current._is_table:
                    raise KeyAlreadyPresent(key)
                self._map[key] = (*current_idx, len(self._body))
                if self._ooo_cache is not None:
                    self._ooo_cache = None
                if self._out_of_order_keys is None:
                    self._out_of_order_keys = {key}
                else:
                    self._out_of_order_keys.add(key)
            else:
                self._map[key] = len(self._body)
            self._body.append((key, item))
            if item._is_table or item._is_aot:
                if self._table_keys is None:
                    self._table_keys = [key]
                else:
                    self._table_keys.append(key)
                if item._is_aot or (item._is_table and item._value._has_aot_or_super):
                    self._mark_has_aot()
            dict.__setitem__(self, key.key, item.value)
        else:
            self._body.append((None, item))

    def _remove_at(self, idx: int) -> None:
        if self._owner_table is not None:
            self._owner_table._invalidate_raw()
        key = self._body[idx][0]
        assert key is not None
        index = self._map.get(key)
        if index is None:
            raise NonExistentKey(key)
        self._clean_inline = False
        if self._validation_cache:
            self._validation_cache.clear()
        if self._ooo_cache is not None:
            self._ooo_cache = None
        self._body[idx] = (None, Null())

        if isinstance(index, tuple):
            index_list = list(index)
            index_list.remove(idx)
            if len(index_list) == 1:
                self._map[key] = index_list.pop()
            else:
                self._map[key] = tuple(index_list)
        else:
            dict.__delitem__(self, key.key)
            self._map.pop(key)

    def remove(self, key: Key | str) -> Container:
        """Remove a key from the container."""
        if self._owner_table is not None:
            self._owner_table._invalidate_raw()
        if type(key) is str:
            idx = self._map.pop(key, None)  # type: ignore[arg-type]
            key_str = key
        else:
            if not isinstance(key, Key):
                key = SingleKey(key)
            idx = self._map.pop(key, None)
            key_str = key.key
        if idx is None:
            raise NonExistentKey(key)

        self._clean_inline = False
        if self._validation_cache:
            self._validation_cache.clear()
        if self._ooo_cache is not None:
            self._ooo_cache = None
        if type(idx) is tuple:
            for i in idx:
                self._body[i] = (None, Null())
        else:
            self._body[idx] = (None, Null())

        dict.__delitem__(self, key_str)

        return self

    def _insert_at(self, idx: int, key: Key | str, item: Any) -> Container:
        if self._owner_table is not None:
            self._owner_table._invalidate_raw()
        if idx > len(self._body) - 1:
            raise ValueError(f"Unable to insert at position {idx}")

        if not isinstance(key, Key):
            key = SingleKey(key)

        item = _item(item)

        if idx > 0:
            previous_item = self._body[idx - 1][1]
            if not (
                isinstance(previous_item, Whitespace)
                or ends_with_whitespace(previous_item)
                or isinstance(item, (AoT, Table))
                or "\n" in previous_item.trivia.trail
            ):
                previous_item.trivia.trail += "\n"

        # Increment indices after the current index
        for k, v in self._map.items():
            if isinstance(v, tuple):
                new_indices = []
                for v_ in v:
                    if v_ >= idx:
                        v_ = v_ + 1

                    new_indices.append(v_)

                self._map[k] = tuple(new_indices)
            elif v >= idx:
                self._map[k] = v + 1

        if key in self._map:
            current_idx = self._map[key]
            if not isinstance(current_idx, tuple):
                current_idx = (current_idx,)
            self._map[key] = (*current_idx, idx)
            if self._ooo_cache is not None:
                self._ooo_cache = None
            self._out_of_order_keys.add(key)
        else:
            self._map[key] = idx
        self._clean_inline = False
        if self._ooo_cache is not None:
            self._ooo_cache = None
        if item._is_table or item._is_aot:
            if self._table_keys is None:
                self._table_keys = [key]
            else:
                self._table_keys.append(key)
            if item._is_aot or (item._is_table and item._value._has_aot_or_super):
                self._mark_has_aot()
        self._body.insert(idx, (key, item))

        dict.__setitem__(self, key.key, item.value)

        return self

    def item(self, key: Key | str) -> Item | OutOfOrderTableProxy:
        """Get an item for the given key."""
        if type(key) is not str and not isinstance(key, Key):
            key = SingleKey(key)

        idx = self._map.get(key)  # type: ignore[arg-type]
        if idx is None:
            raise NonExistentKey(key)

        if type(idx) is tuple:
            if not self._parsed:
                oc = self._ooo_cache
                if oc is not None:
                    cached = oc.get(idx)
                    if cached is not None:
                        return cached
                else:
                    oc = {}
                    self._ooo_cache = oc
                proxy = OutOfOrderTableProxy(self, idx)
                oc[idx] = proxy
                return proxy
            return OutOfOrderTableProxy(self, idx)

        return self._body[idx][1]

    def last_item(self) -> Item | None:
        """Get the last item."""
        if self._body:
            return self._body[-1][1]
        return None

    def as_string(self) -> str:
        """Render as TOML string."""
        parts: list[str] = []
        append = parts.append
        body = self._body
        if self._has_aot_or_super:
            for path, aot in _header_less_aots(body):
                append(_render_empty_aot(path, aot))
        for k, v in body:
            if k is not None:
                if v._is_aot:
                    if not v._body:
                        continue
                    if "\n" not in v._trivia.indent and _needs_nl(parts, 0):
                        append("\n")
                    self._write_aot(parts, k, v, None)
                elif v._is_table:
                    if "\n" not in v._trivia.indent and _needs_nl(parts, 0):
                        append("\n")
                    self._write_table(parts, k, v, None)
                else:
                    vr = v._raw or v._raw_src
                    if vr is not None:
                        vt = v._trivia
                        append(f"{vt.indent}{k._original}{k.sep}{vr}{vt.comment_ws}{vt.comment}{vt.trail}")
                    else:
                        self._write_simple_item(parts, k, v, None)
            elif v._is_ws:
                append(v._s)
            elif v._is_comment:
                vt = v._trivia
                vc = vt.comment
                append(f"{vt.indent}{vc if type(vc) is str else decode(vc)}{vt.trail}")
            elif not v._is_null:
                append(v.as_string())
        return "".join(parts)

    def _write_table(
        self, parts: list[str], key: Key, table: Table, prefix: str | None
    ) -> None:
        start_idx = len(parts)
        append = parts.append
        if table.display_name is not None:
            _key = table.display_name
        else:
            _key = key._original
            if prefix is not None:
                _key = prefix + "." + _key

        tt = table._trivia
        tval = table._value
        tbody = tval._body
        header_emitted = True if (table._is_super_table is False and not key._dotted) else _emits_header(key, table)
        if header_emitted:
            open_, close = ("[[", "]]") if table._is_aot_element else ("[", "]")
            k_str = _key if type(_key) is str else decode(_key)
            c_str = tt.comment if type(tt.comment) is str else decode(tt.comment)
            nl_trivia = (
                "\n" if "\n" not in tt.trail and dict.__len__(tval) > 0 else ""
            )
            append(
                f"{tt.indent}{open_}{k_str}{close}{tt.comment_ws}{c_str}{tt.trail}{nl_trivia}"
            )
            if tval._has_aot_or_super:
                for path, aot in _header_less_aots(tbody):
                    append(_render_empty_aot(path, aot))
        elif tt.indent == "\n":
            append("\n")

        key_dotted = key._dotted
        sub_prefix_simple = _key if key_dotted else None
        for k, v in tbody:
            if k is None:
                if v._is_ws:
                    append(v._s)
                elif v._is_comment:
                    vt = v._trivia
                    vc = vt.comment
                    append(f"{vt.indent}{vc if type(vc) is str else decode(vc)}{vt.trail}")
                elif not v._is_null:
                    append(v.as_string())
            elif v._is_table:
                if "\n" not in v._trivia.indent and _needs_nl(parts, start_idx):
                    append("\n")
                if v.is_super_table() and k._dotted and not key_dotted:
                    self._write_table(parts, k, v, None)
                else:
                    self._write_table(parts, k, v, _key)
            elif v._is_aot:
                if not v._body:
                    continue
                if "\n" not in v._trivia.indent and _needs_nl(parts, start_idx):
                    append("\n")
                self._write_aot(parts, k, v, _key)
            else:
                vr = v._raw or v._raw_src
                if vr is not None:
                    vt = v._trivia
                    kp = f"{sub_prefix_simple}.{k._original}" if sub_prefix_simple is not None else k._original
                    append(f"{vt.indent}{kp}{k.sep}{vr}{vt.comment_ws}{vt.comment}{vt.trail}")
                else:
                    self._write_simple_item(parts, k, v, sub_prefix_simple)

    def _write_aot(
        self, parts: list[str], key: Key, aot: AoT, prefix: str | None
    ) -> None:
        _key = key._original
        if prefix is not None:
            _key = prefix + "." + _key
        if type(_key) is not str:
            _key = decode(_key)
        for table in aot._body:
            self._write_aot_table(parts, table, _key)

    def _write_aot_table(
        self, parts: list[str], table: Table, _key: str
    ) -> None:
        if table._raw_src is not None:
            parts.append(table._raw_src)
            return
        append = parts.append
        tt = table._trivia
        c_str = tt.comment if type(tt.comment) is str else decode(tt.comment)
        append(f"{tt.indent}[[{_key}]]{tt.comment_ws}{c_str}{tt.trail}")
        tval = table._value
        tbody = tval._body
        if tval._has_aot_or_super:
            for path, aot in _header_less_aots(tbody):
                append(_render_empty_aot(path, aot))
        for k, v in tbody:
            if k is None:
                if v._is_ws:
                    append(v._s)
                elif v._is_comment:
                    vt = v._trivia
                    vc = vt.comment
                    append(f"{vt.indent}{vc if type(vc) is str else decode(vc)}{vt.trail}")
                elif not v._is_null:
                    append(v.as_string())
            elif v._is_table:
                if v.is_super_table() and k._dotted:
                    self._write_table(parts, k, v, None)
                else:
                    self._write_table(parts, k, v, _key)
            elif v._is_aot:
                if not v._body:
                    continue
                self._write_aot(parts, k, v, _key)
            else:
                vr = v._raw or v._raw_src
                if vr is not None:
                    vt = v._trivia
                    append(f"{vt.indent}{k._original}{k.sep}{vr}{vt.comment_ws}{vt.comment}{vt.trail}")
                else:
                    self._write_simple_item(parts, k, v, None)

    def _write_simple_item(
        self, parts: list[str], key: Key, item: Item, prefix: str | None
    ) -> None:
        _key = key._original
        if prefix is not None:
            _key = prefix + "." + _key
        if type(_key) is not str:
            _key = decode(_key)
        t = item._trivia
        if item._is_inline_table or item._is_array:
            parts.append(f"{t.indent}{_key}{key.sep}")
            item._write_to(parts)
            if t.comment_ws or t.comment:
                c_s = t.comment if type(t.comment) is str else decode(t.comment)
                parts.append(f"{t.comment_ws}{c_s}{t.trail}")
            elif t.trail:
                parts.append(t.trail)
            return
        val_s = item.as_string()
        if type(val_s) is not str:
            val_s = decode(val_s)
        if not (t.indent or t.comment_ws or t.comment):
            parts.append(f"{_key}{key.sep}{val_s}{t.trail}")
            return
        c_s = t.comment if type(t.comment) is str else decode(t.comment)
        parts.append(f"{t.indent}{_key}{key.sep}{val_s}{t.comment_ws}{c_s}{t.trail}")

    def _render_table(self, key: Key, table: Table, prefix: str | None = None) -> str:
        parts: list[str] = []
        self._write_table(parts, key, table, prefix)
        return "".join(parts)

    def _render_aot(self, key: Key, aot: AoT, prefix: str | None = None) -> str:
        parts: list[str] = []
        self._write_aot(parts, key, aot, prefix)
        return "".join(parts)

    def _render_aot_table(self, table: Table, prefix: str | None = None) -> str:
        parts: list[str] = []
        k = prefix or ""
        self._write_aot_table(parts, table, k if type(k) is str else decode(k))
        return "".join(parts)

    def _render_simple_item(
        self, key: Key | None, item: Item, prefix: str | None = None
    ) -> str:
        if key is None:
            return item.as_string()
        parts: list[str] = []
        self._write_simple_item(parts, key, item, prefix)
        return parts[0]

    def __len__(self) -> int:
        return dict.__len__(self)

    def __iter__(self) -> Iterator[str]:
        return iter(dict.keys(self))

    # Dictionary methods
    def __getitem__(self, key: Key | str) -> Any:
        if type(key) is not str and not isinstance(key, Key):
            key = SingleKey(key)
        idx = self._map.get(key)  # type: ignore[arg-type]
        if idx is None:
            raise NonExistentKey(key)
        if type(idx) is tuple:
            if not self._parsed:
                oc = self._ooo_cache
                if oc is not None:
                    cached = oc.get(idx)
                    if cached is not None:
                        return cached
                else:
                    oc = {}
                    self._ooo_cache = oc
                proxy = OutOfOrderTableProxy(self, idx)
                oc[idx] = proxy
                return proxy
            return OutOfOrderTableProxy(self, idx)
        it = self._body[idx][1]
        return it._value if it._is_bool else it

    def __contains__(self, key: object) -> bool:
        if type(key) is not str and not isinstance(key, Key):
            key = SingleKey(key)  # type: ignore[arg-type]
        idx = self._map.get(key)  # type: ignore[arg-type]
        if idx is None:
            return False
        if type(idx) is tuple:
            vc = self._validation_cache
            validated, _ = vc.get(key, (0, None)) if vc is not None else (0, None)  # type: ignore[arg-type]
            if not (self._parsed and validated == len(idx)):
                OutOfOrderTableProxy(self, idx)
        return True

    def _item_for_key(
        self, key: Key | str, value: object, parent: Item | None = None
    ) -> Item:
        if type(value) is str:
            idx = self._map.get(key)  # type: ignore[arg-type]
            if idx is not None and type(idx) is int:
                previous = self._body[idx][1]
                if previous._is_string and previous._t is StringType.SLL:
                    try:
                        return String.from_raw(value, StringType.SLL)
                    except InvalidStringError:
                        pass
        elif isinstance(value, str) and not isinstance(value, String):
            previous = self.get(key)
            if isinstance(previous, String) and previous._t is StringType.SLL:
                try:
                    return String.from_raw(value, StringType.SLL)
                except InvalidStringError:
                    pass
        return _item(value, _parent=parent)

    def __setitem__(self, key: Key | str, value: Any) -> None:
        if type(key) is not str and not isinstance(key, Key):
            key = SingleKey(key)
        idx = self._map.get(key)  # type: ignore[arg-type]
        if idx is not None:
            if type(idx) is tuple:
                old_key = self._body[idx[0]][0]
                vc = self._validation_cache
                validated, _ = vc.get(old_key, (0, None)) if vc is not None else (0, None)  # type: ignore[arg-type]
                if not (self._parsed and validated == len(idx)):
                    OutOfOrderTableProxy(self, idx)
            if not isinstance(value, Item):
                value = self._item_for_key(key, value)
            self._replace_at(idx, key, value)
        else:
            self.append(key, value)

    def __delitem__(self, key: Key | str) -> None:
        self.remove(key)

    def setdefault(self, key: Key | str, default: Any = None) -> Any:
        if key not in self:
            self[key] = default
        return self[key]

    def _replace(self, key: Key | str, new_key: Key | str, value: Item) -> None:
        if not isinstance(key, Key):
            key = SingleKey(key)

        idx = self._map.get(key)
        if idx is None:
            raise NonExistentKey(key)

        self._replace_at(idx, new_key, value)

    def _replace_at(
        self, idx: int | tuple[int, ...], new_key: Key | str, value: Item
    ) -> None:
        if self._owner_table is not None:
            self._owner_table._invalidate_raw()
        if not isinstance(value, Item):
            value = _item(value)
        if self._validation_cache:
            self._validation_cache.clear()
        if self._ooo_cache is not None:
            self._ooo_cache = None

        if type(idx) is tuple:
            self._clean_inline = False
            for i in idx[1:]:
                self._body[i] = (None, Null())
            idx = idx[0]

        k, v = self._body[idx]
        assert k is not None
        val_is_ta = value._is_table or value._is_aot
        v_is_ta = v._is_table or v._is_aot
        if val_is_ta:
            if self._table_keys is None:
                self._table_keys = [k]
            else:
                self._table_keys.append(k)
            if value._is_aot or (value._is_table and value._value._has_aot_or_super):
                self._mark_has_aot()

        dotted_to_header = k._dotted and (
            value._is_aot or (value._is_table and not value.is_super_table())
        )
        reposition_dotted = dotted_to_header and any(
            not (cur_val._is_null or cur_val._is_ws)
            and not (
                (cur_val._is_table or cur_val._is_aot)
                and (cur_key is None or not cur_key._dotted)
            )
            for cur_key, cur_val in self._body[idx + 1 :]
        )
        if not isinstance(new_key, Key):
            if val_is_ta != v_is_ta or new_key != k.key or dotted_to_header:
                new_key = SingleKey(new_key)
            else:
                new_key = k

        if new_key is not k:
            del self._map[k]
            self._map[new_key] = idx
            if new_key.key != k.key:
                dict.__delitem__(self, k.key)
        else:
            self._map[new_key] = idx

        if val_is_ta != v_is_ta or reposition_dotted:
            self._clean_inline = False
            self.remove(k)
            if val_is_ta:
                for i in range(idx, len(self._body)):
                    cur_key, cur_val = self._body[i]
                    if (cur_val._is_aot or cur_val._is_table) and not (
                        cur_key is not None and cur_key._dotted
                    ):
                        self._insert_at(i, new_key, value)
                        idx = i
                        break
                else:
                    idx = -1
                    self.append(new_key, value)
            else:
                idx = -1
                self.append(new_key, value)
        else:
            if not (value._is_ws or value._is_aot):
                vt = value._trivia
                ovt = v._trivia
                vt.indent = ovt.indent
                vt.comment_ws = vt.comment_ws or ovt.comment_ws
                vt.comment = vt.comment or ovt.comment
                vt.trail = ovt.trail
            self._body[idx] = (new_key, value)

        if value is not v and (value._is_table or value._is_aot):
            value.invalidate_display_name()

        if value._is_table:
            result = self._previous_item_with_index()
            assert result is not None
            last, _ = result
            idx = last if idx < 0 else idx
            has_ws = ends_with_whitespace(value)
            replace_has_ws = (
                v._is_table
                and bool(v._value._body)
                and v._value._body[-1][1]._is_ws
            )
            next_ws = idx < last and self._body[idx + 1][1]._is_ws
            if (idx < last or replace_has_ws) and not (next_ws or has_ws):
                value.append(None, Whitespace("\n"))

            dict.__setitem__(self, new_key.key, value._value)
        else:
            dict.__setitem__(self, new_key.key, value.value)

    def __str__(self) -> str:
        return str(self.value)

    def __repr__(self) -> str:
        return repr(self.value)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, dict):
            return NotImplemented

        return bool(_equal_with_nan(self.value, other))

    def _getstate(self, protocol: int) -> tuple[bool]:
        return (self._parsed,)

    def __reduce__(self) -> tuple[type, tuple[bool], tuple[Any, ...]]:
        return self.__reduce_ex__(2)

    def __reduce_ex__(self, protocol: int) -> tuple[type, tuple[bool], tuple[Any, ...]]:  # type: ignore[override]
        return (
            self.__class__,
            self._getstate(protocol),
            (self._map, self._body, self._parsed, self._table_keys),
        )

    def __setstate__(self, state: tuple[Any, ...]) -> None:
        self._map = state[0]
        self._body = state[1]
        self._parsed = state[2]
        self._table_keys = state[3]
        self._clean_inline = False
        self._owner_table = None
        self._has_aot_or_super = True
        self._ooo_cache = None
        self._validation_cache = None
        ooo = {k for k, v in self._map.items() if isinstance(v, tuple)}
        self._out_of_order_keys = ooo or None

        for key, item in self._body:
            if key is not None:
                dict.__setitem__(self, key.key, item.value)

    def copy(self) -> Self:
        return copy.copy(self)

    def __copy__(self) -> Self:
        c = self.__class__(self._parsed)
        for k, v in dict.items(self):
            dict.__setitem__(c, k, v)

        c._body += self.body
        c._map.update(self._map)
        if self._table_keys is not None:
            c._table_keys = list(self._table_keys)
        if self._out_of_order_keys is not None:
            c._out_of_order_keys = set(self._out_of_order_keys)
        c._clean_inline = self._clean_inline
        c._owner_table = None
        c._has_aot_or_super = self._has_aot_or_super
        c._ooo_cache = None

        return c

    def _previous_item_with_index(
        self, idx: int | None = None, ignore: tuple[type, ...] = (Null,)
    ) -> tuple[int, Item] | None:
        """Find the immediate previous item before index ``idx``"""
        if idx is None or idx > len(self._body):
            idx = len(self._body)
        for i in range(idx - 1, -1, -1):
            v = self._body[i][-1]
            if not isinstance(v, ignore):
                return i, v
        return None

    def _previous_item(
        self, idx: int | None = None, ignore: tuple[type, ...] = (Null,)
    ) -> Item | None:
        """Find the immediate previous item before index ``idx``.
        If ``idx`` is not given, the last item is returned.
        """
        prev = self._previous_item_with_index(idx, ignore)
        return prev[-1] if prev else None


def _clone_for_validation(v: Item) -> Item:
    if v._is_table:
        c = Container(True)
        for ck, cv in v._value._body:
            if ck is None:
                continue
            if cv._is_table or cv._is_aot:
                cv = _clone_for_validation(cv)
            c._raw_append(ck, cv)
        return Table(
            c,
            v._trivia,
            v._is_aot_element,
            v._is_super_table,
            v.name,
            v.display_name,
        )
    if v._is_aot:
        return AoT([_clone_for_validation(t) for t in v._body], name=v.name, parsed=True)  # type: ignore[misc]
    return v


class OutOfOrderTableProxy(_CustomDict):  # type: ignore[type-arg]
    @staticmethod
    def validate(
        container: Container,
        indices: tuple[int, ...],
        temp_container: Container | None = None,
    ) -> Container:
        """Validate out of order tables in the given container"""
        if temp_container is None:
            temp_container = Container(True)
        for i in indices:
            _, item = container._body[i]
            if item._is_table:
                for k, v in item._value._body:
                    if k is None:
                        continue
                    if v._is_table or v._is_aot:
                        v = _clone_for_validation(v)
                    temp_container.append(k, v, validate=True)

        temp_container._validate_out_of_order_table()
        return temp_container

    def __init__(self, container: Container, indices: tuple[int, ...]) -> None:
        self._container = container
        internal = Container(True)
        self._internal_container = internal
        self._tables: list[Table] = []
        self._tables_map: dict[Key, list[int]] = {}

        tables = self._tables
        tmap = self._tables_map
        cbody = container._body
        for i in indices:
            _, _it = cbody[i]
            if _it._is_table:
                table_idx = len(tables)
                tables.append(_it)
                for k, v in _it._value._body:
                    if k is None:
                        continue
                    if v._is_aot:
                        merged = self._merge_aot_fragment(k, v)
                        if merged is not None:
                            v = merged
                        else:
                            internal._raw_append(k, v)
                    else:
                        internal._raw_append(k, v)
                    key_indices = tmap.get(k)
                    if key_indices is None:
                        tmap[k] = [table_idx]
                    elif key_indices[-1] != table_idx:
                        key_indices.append(table_idx)
                    dict.__setitem__(self, k.key, v)

        if internal._out_of_order_keys:
            internal._validate_out_of_order_table()

    def _merge_aot_fragment(self, key: Key | None, item: Item) -> AoT | None:
        internal = self._internal_container
        if key is None or not item._is_aot:
            return None
        idx = internal._map.get(key)
        if idx is None or type(idx) is tuple:
            return None
        existing = internal._body[idx][1]
        if not existing._is_aot:
            return None

        merged = AoT([*existing._body, *item._body], parsed=True)
        internal._body[idx] = (internal._body[idx][0], merged)
        dict.__setitem__(internal, key.key, merged.value)
        return merged

    def unwrap(self) -> dict[str, Any]:
        return self._internal_container.unwrap()

    @property
    def value(self) -> dict[str, Any]:
        return self._internal_container.value

    def __str__(self) -> str:
        return str(self.value)

    def __repr__(self) -> str:
        return repr(self.value)

    def __contains__(self, key: object) -> bool:
        return key in self._internal_container

    def __getitem__(self, key: Key | str) -> Any:
        return self._internal_container[key]

    def __setitem__(self, key: Key | str, value: Any) -> None:
        def _is_ta(it: Any) -> bool:
            if isinstance(it, Item):
                return it._is_table or it._is_aot
            t = type(it)
            if t is dict:
                return True
            if t is list or t is tuple:
                return bool(it) and all(type(x) is dict or isinstance(x, dict) for x in it)
            if t in (str, int, float, bool):
                return False
            conv = _item(it)
            return conv._is_table or conv._is_aot

        _key: Key = key if (type(key) is SingleKey or isinstance(key, Key)) else SingleKey(key)

        if _key in self._tables_map:
            map_indices = self._tables_map[_key]
            while len(map_indices) > 1:
                table = self._tables[map_indices.pop()]
                del table[key]
                if not table:
                    self._remove_table(table)
            old_value = self._tables[map_indices[0]]._value.item(key)
            old_is_ta = (
                isinstance(old_value, OutOfOrderTableProxy)
                or old_value._is_table
                or old_value._is_aot
            )
            if old_is_ta and not _is_ta(value):
                del self._tables[map_indices[0]][key]
                del self._tables_map[_key]
                self[key] = value
                return
            self._tables[map_indices[0]][key] = value
        elif self._tables:
            table_index = 0
            if not _is_ta(value):
                for i, table in enumerate(self._tables):
                    if any(
                        ck is not None and not (cv._is_table or cv._is_aot)
                        for ck, cv in table._value._body
                    ):
                        table_index = i
                        break
                else:
                    for i, table in enumerate(self._tables):
                        if not table.is_super_table():
                            table_index = i
                            break
            self._tables[table_index][key] = value
            self._tables_map[_key] = [table_index]
        else:
            self._container[key] = value

        self._internal_container[key] = value
        if key is not None:
            dict.__setitem__(self, key.key if isinstance(key, Key) else key, value)

    def _remove_table(self, table: Table) -> None:
        self._tables.remove(table)
        for idx, body_item in enumerate(self._container._body):
            if body_item[1] is table:
                self._container._remove_at(idx)
                break

    def __delitem__(self, key: Key | str) -> None:
        _key: Key = key if (type(key) is SingleKey or isinstance(key, Key)) else SingleKey(key)
        if _key not in self._tables_map:
            raise NonExistentKey(key)

        for i in reversed(self._tables_map[_key]):
            table = self._tables[i]
            del table[key]
            if not table and len(self._tables) > 1:
                self._remove_table(table)

        del self._tables_map[_key]
        del self._internal_container[key]
        if key is not None:
            dict.__delitem__(self, key.key if isinstance(key, Key) else key)

    def __iter__(self) -> Iterator[str]:
        return iter(dict.keys(self))

    def __len__(self) -> int:
        return dict.__len__(self)

    def setdefault(self, key: Key | str, default: Any = None) -> Any:
        if key not in self:
            self[key] = default
        return self[key]


def ends_with_whitespace(it: Any) -> bool:
    """Returns ``True`` if the given item ``it`` is a ``Table`` or ``AoT`` object
    ending with a ``Whitespace``.
    """
    if it is None or not isinstance(it, Item):
        return False
    if it._is_ws:
        return True
    if it._is_table:
        previous = it._value._previous_item()
        return previous is not None and ends_with_whitespace(previous)
    return it._is_aot and len(it._body) > 0 and ends_with_whitespace(it._body[-1])


def _equal_with_nan(left: Any, right: Any) -> bool:
    if isinstance(left, dict) and isinstance(right, dict):
        if left.keys() != right.keys():
            return False
        return all(_equal_with_nan(left[k], right[k]) for k in left)

    if isinstance(left, list) and isinstance(right, list):
        if len(left) != len(right):
            return False
        return all(_equal_with_nan(l, r) for l, r in zip(left, right))  # noqa: E741

    if isinstance(left, float) and isinstance(right, float):
        if math.isnan(left) and math.isnan(right):
            return True

    return bool(left == right)
