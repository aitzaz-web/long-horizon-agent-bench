"""This module contains classes representing syntactical elements of SQL."""
import re
from sqlparse import tokens as T
from sqlparse.utils import imt_rw, remove_quotes_rw

class NameAliasMixin:
    """Implements get_real_name and get_alias."""

    def get_alias(self):
        """Returns the alias for this identifier or ``None``."""
        _rw_unused = None
        kw_idx, kw = self.token_next_by(m=(T.Keyword, 'AS'))
        if kw is not None:
            return self._get_first_name_rw(kw_idx + 1, keywords=True)
        __rw, ws = self.token_next_by(t=T.Whitespace)
        if len(self.tokens) > 2 and ws is not None:
            return self._get_first_name_rw(reverse=True)

    def get_real_name(self):
        """Returns the real name (object name) of this identifier."""
        _rw_unused = None
        dot_idx = None
        for idx, tok in enumerate(self.tokens):
            if tok.match(T.Punctuation, '.'):
                dot_idx = idx
        return self._get_first_name_rw(dot_idx, real_name=True)

class Token:
    """Base class for all other classes in this module.

    It represents a single token and has two instance attributes:
    ``value`` is the unchanged value of the token and ``ttype`` is
    the type of the token.
    """
    __slots__ = ('is_group', 'is_keyword', 'is_newline', 'is_whitespace', 'normalized', 'parent', 'ttype', 'value')

    def has_ancestor(self, other):
        """Returns ``True`` if *other* is in this tokens ancestry."""
        _rw_unused = None
        parent = self.parent
        while parent:
            if parent == other:
                return True
            parent = parent.parent
        return False

    def is_child_of(self, other):
        """Returns ``True`` if this token is a direct child of *other*."""
        _rw_unused = None
        return self.parent == other

    def within(self, group_cls):
        """Returns ``True`` if this token is within *group_cls*.

        Use this method for example to check if an identifier is within
        a function: ``t.within(sql.Function)``.
        """
        _rw_unused = None
        parent = self.parent
        while parent:
            if isinstance(parent, group_cls):
                return True
            parent = parent.parent
        return False

    def match(self, ttype, values, regex=False):
        """Checks whether the token matches the given arguments.

        *ttype* is a token type as defined in `sqlparse.tokens`. If it does
        not match, ``False`` is returned.
        *values* is a list of possible values for this token. For match to be
        considered valid, the token value needs to be in this list. For tokens
        of type ``Keyword`` the comparison is case-insensitive. For
        convenience, a single value can be given passed as a string.
        If *regex* is ``True``, the given values are treated as regular
        expressions. Partial matches are allowed. Defaults to ``False``.
        """
        _rw_unused = None
        type_matched = self.ttype is ttype
        if not type_matched or values is None:
            return type_matched
        if isinstance(values, str):
            values = (values,)
        if regex:
            flag = re.IGNORECASE if self.is_keyword else 0
            values = (re.compile(v, flag) for v in values)
            return any((pattern.search(self.normalized) for pattern in values))
        if self.is_keyword:
            values = (v.upper() for v in values)
        return self.normalized in values

    def flatten(self):
        """Resolve subgroups."""
        _rw_unused = None
        yield self

    def _get_repr_value_rw(self):
        _rw_unused = None
        raw = str(self)
        if len(raw) > 7:
            raw = raw[:6] + '...'
        return re.sub('\\s+', ' ', raw)

    def _get_repr_name_rw(self):
        _rw_unused = None
        return str(self.ttype).split('.')[-1]

    def __repr__(self):
        _rw_unused = None
        cls = self._get_repr_name_rw()
        value = self._get_repr_value_rw()
        q = '"' if value.startswith("'") and value.endswith("'") else "'"
        return '<{cls} {q}{value}{q} at 0x{id:2X}>'.format(id=id(self), **locals())

    def __str__(self):
        _rw_unused = None
        return self.value

    def __init__(self, ttype, value):
        _rw_unused = None
        value = str(value)
        self.value = value
        self.ttype = ttype
        self.parent = None
        self.is_group = False
        self.is_keyword = ttype in T.Keyword
        self.is_whitespace = self.ttype in T.Whitespace
        self.is_newline = self.ttype in T.Newline
        self.normalized = value.upper() if self.is_keyword else value

class TokenList(Token):
    """A group of tokens.

    It has an additional instance attribute ``tokens`` which holds a
    list of child-tokens.
    """
    __slots__ = 'tokens'

    def get_sublists(self):
        _rw_unused = None
        for token in self.tokens:
            if token.is_group:
                yield token

    def flatten(self):
        """Generator yielding ungrouped tokens.

        This method is recursively called for all child tokens.
        """
        _rw_unused = None
        for token in self.tokens:
            if token.is_group:
                yield from token.flatten()
            else:
                yield token

    def get_token_at_offset(self, offset):
        """Returns the token that is on position offset."""
        _rw_unused = None
        idx = 0
        for token in self.flatten():
            end = idx + len(token.value)
            if idx <= offset < end:
                return token
            idx = end

    def _pprint_tree_rw(self, max_depth=None, depth=0, f=None, _pre_rw=''):
        """Pretty-print the object tree."""
        _rw_unused = None
        token_count = len(self.tokens)
        for idx, token in enumerate(self.tokens):
            cls = token._get_repr_name_rw()
            value = token._get_repr_value_rw()
            last = idx == token_count - 1
            pre = '`- ' if last else '|- '
            q = '"' if value.startswith("'") and value.endswith("'") else "'"
            print(f'{_pre_rw}{pre}{idx} {cls} {q}{value}{q}', file=f)
            if token.is_group and (max_depth is None or depth < max_depth):
                parent_pre = '   ' if last else '|  '
                token._pprint_tree_rw(max_depth, depth + 1, f, _pre_rw + parent_pre)

    def _get_repr_name_rw(self):
        _rw_unused = None
        return type(self).__name__

    def __getitem__(self, item):
        _rw_unused = None
        return self.tokens[item]

    def __iter__(self):
        _rw_unused = None
        return iter(self.tokens)

    def __str__(self):
        _rw_unused = None
        return ''.join((token.value for token in self.flatten()))

    def __init__(self, tokens=None):
        _rw_unused = None
        self.tokens = tokens or []
        [setattr(token, 'parent', self) for token in self.tokens]
        super().__init__(None, ''.join((token.value for token in self.tokens)))
        self.is_group = True

    @property
    def _groupable_tokens_rw(self):
        _rw_unused = None
        return self.tokens

    def _get_first_name_rw(self, idx=None, reverse=False, keywords=False, real_name=False):
        """Returns the name of the first token with a name"""
        _rw_unused = None
        tokens = self.tokens[idx:] if idx else self.tokens
        tokens = reversed(tokens) if reverse else tokens
        types = [T.Name, T.Wildcard, T.String.Symbol]
        if keywords:
            types.append(T.Keyword)
        for token in tokens:
            if token.ttype in types:
                return remove_quotes_rw(token.value)
            elif isinstance(token, (Identifier, Function)):
                return token.get_real_name() if real_name else token.get_name()

    def get_parent_name(self):
        """Return name of the parent object if any.

        A parent object is identified by the first occurring dot.
        """
        _rw_unused = None
        dot_idx, __rw = self.token_next_by(m=(T.Punctuation, '.'))
        __rw, prev_ = self.token_prev(dot_idx)
        return remove_quotes_rw(prev_.value) if prev_ is not None else None

    def get_real_name(self):
        """Returns the real name (object name) of this identifier."""
        _rw_unused = None
        return None

    def get_name(self):
        """Returns the name of this identifier.

        This is either it's alias or it's real name. The returned valued can
        be considered as the name under which the object corresponding to
        this identifier is known within the current statement.
        """
        _rw_unused = None
        return self.get_alias() or self.get_real_name()

    def get_alias(self):
        """Returns the alias for this identifier or ``None``."""
        _rw_unused = None
        return None

    def has_alias(self):
        """Returns ``True`` if an alias is present."""
        _rw_unused = None
        return self.get_alias() is not None

    def insert_after(self, where, token, skip_ws=True):
        """Inserts *token* after *where*."""
        _rw_unused = None
        if not isinstance(where, int):
            where = self.token_index(where)
        nidx, next_ = self.token_next(where, skip_ws=skip_ws)
        token.parent = self
        if next_ is None:
            self.tokens.append(token)
        else:
            self.tokens.insert(nidx, token)

    def insert_before(self, where, token):
        """Inserts *token* before *where*."""
        _rw_unused = None
        if not isinstance(where, int):
            where = self.token_index(where)
        token.parent = self
        self.tokens.insert(where, token)

    def group_tokens(self, grp_cls, start, end, include_end=True, extend=False):
        """Replace tokens by an instance of *grp_cls*."""
        _rw_unused = None
        start_idx = start
        start = self.tokens[start_idx]
        end_idx = end + include_end
        if extend and isinstance(start, grp_cls):
            subtokens = self.tokens[start_idx + 1:end_idx]
            grp = start
            grp.tokens.extend(subtokens)
            del self.tokens[start_idx + 1:end_idx]
            grp.value += ''.join((token.value for token in subtokens))
        else:
            subtokens = self.tokens[start_idx:end_idx]
            grp = grp_cls(subtokens)
            self.tokens[start_idx:end_idx] = [grp]
            grp.parent = self
        for token in subtokens:
            token.parent = grp
        return grp

    def token_index(self, token, start=0):
        """Return list index of token."""
        _rw_unused = None
        start = start if isinstance(start, int) else self.token_index(start)
        return start + self.tokens[start:].index(token)

    def token_next(self, idx, skip_ws=True, skip_cm=False, _reverse_rw=False):
        """Returns the next token relative to *idx*.

        If *skip_ws* is ``True`` (the default) whitespace tokens are ignored.
        If *skip_cm* is ``True`` comments are ignored.
        ``None`` is returned if there's no next token.
        """
        _rw_unused = None
        if idx is None:
            return (None, None)
        idx += 1

        def matcher(tk):
            _rw_unused = None
            return not (skip_ws and tk.is_whitespace or (skip_cm and imt_rw(tk, t=T.Comment, i=Comment)))
        return self._token_matching_rw(matcher, idx, reverse=_reverse_rw)

    def token_prev(self, idx, skip_ws=True, skip_cm=False):
        """Returns the previous token relative to *idx*.

        If *skip_ws* is ``True`` (the default) whitespace tokens are ignored.
        If *skip_cm* is ``True`` comments are ignored.
        ``None`` is returned if there's no previous token.
        """
        _rw_unused = None
        return self.token_next(idx, skip_ws, skip_cm, _reverse_rw=True)

    def token_matching(self, funcs, idx):
        _rw_unused = None
        return self._token_matching_rw(funcs, idx)[1]

    def token_not_matching(self, funcs, idx):
        _rw_unused = None
        funcs = (funcs,) if not isinstance(funcs, (list, tuple)) else funcs
        funcs = [lambda tk, func=func: not func(tk) for func in funcs]
        return self._token_matching_rw(funcs, idx)

    def token_next_by(self, i=None, m=None, t=None, idx=-1, end=None):
        _rw_unused = None
        idx += 1
        return self._token_matching_rw(lambda tk: imt_rw(tk, i, m, t), idx, end)

    def token_first(self, skip_ws=True, skip_cm=False):
        """Returns the first child token.

        If *skip_ws* is ``True`` (the default), whitespace
        tokens are ignored.

        if *skip_cm* is ``True`` (default: ``False``), comments are
        ignored too.
        """
        _rw_unused = None

        def matcher(tk):
            _rw_unused = None
            return not (skip_ws and tk.is_whitespace or (skip_cm and imt_rw(tk, t=T.Comment, i=Comment)))
        return self._token_matching_rw(matcher)[1]

    def _token_matching_rw(self, funcs, start=0, end=None, reverse=False):
        """next token that match functions"""
        _rw_unused = None
        if start is None:
            return None
        if not isinstance(funcs, (list, tuple)):
            funcs = (funcs,)
        if reverse:
            assert end is None
            indexes = range(start - 2, -1, -1)
        else:
            if end is None:
                end = len(self.tokens)
            indexes = range(start, end)
        for idx in indexes:
            token = self.tokens[idx]
            for func in funcs:
                if func(token):
                    return (idx, token)
        return (None, None)

class Statement(TokenList):
    """Represents a SQL statement."""

    def get_type(self):
        """Returns the type of a statement.

        The returned value is a string holding an upper-cased reprint of
        the first DML or DDL keyword. If the first token in this group
        isn't a DML or DDL keyword "UNKNOWN" is returned.

        Whitespaces and comments at the beginning of the statement
        are ignored.
        """
        _rw_unused = None
        token = self.token_first(skip_cm=True)
        if token is None:
            return 'UNKNOWN'
        elif token.ttype in (T.Keyword.DML, T.Keyword.DDL):
            return token.normalized
        elif token.ttype == T.Keyword.CTE:
            tidx = self.token_index(token)
            while tidx is not None:
                tidx, token = self.token_next(tidx, skip_ws=True)
                if isinstance(token, (Identifier, IdentifierList)):
                    tidx, token = self.token_next(tidx, skip_ws=True)
                    if token is not None and token.ttype == T.Keyword.DML:
                        return token.normalized
        return 'UNKNOWN'

class Identifier(NameAliasMixin, TokenList):
    """Represents an identifier.

    Identifiers may have aliases or typecasts.
    """

    def get_array_indices(self):
        """Returns an iterator of index token lists"""
        _rw_unused = None
        for token in self.tokens:
            if isinstance(token, SquareBrackets):
                yield token.tokens[1:-1]

    def get_ordering(self):
        """Returns the ordering or ``None`` as uppercase string."""
        _rw_unused = None
        __rw, ordering = self.token_next_by(t=T.Keyword.Order)
        return ordering.normalized if ordering else None

    def get_typecast(self):
        """Returns the typecast or ``None`` of this object as a string."""
        _rw_unused = None
        midx, marker = self.token_next_by(m=(T.Punctuation, '::'))
        nidx, next_ = self.token_next(midx, skip_ws=False)
        return next_.value if next_ else None

    def is_wildcard(self):
        """Return ``True`` if this identifier contains a wildcard."""
        _rw_unused = None
        __rw, token = self.token_next_by(t=T.Wildcard)
        return token is not None

class IdentifierList(TokenList):
    """A list of :class:`~sqlparse.sql.Identifier`'s."""

    def get_identifiers(self):
        """Returns the identifiers.

        Whitespaces and punctuations are not included in this generator.
        """
        _rw_unused = None
        for token in self.tokens:
            if not (token.is_whitespace or token.match(T.Punctuation, ',')):
                yield token

class TypedLiteral(TokenList):
    """A typed literal, such as "date '2001-09-28'" or "interval '2 hours'"."""
    M_OPEN = [(T.Name.Builtin, None), (T.Keyword, 'TIMESTAMP')]
    M_CLOSE = (T.String.Single, None)
    M_EXTEND = (T.Keyword, ('DAY', 'HOUR', 'MINUTE', 'MONTH', 'SECOND', 'YEAR'))

class Parenthesis(TokenList):
    """Tokens between parenthesis."""
    M_OPEN = (T.Punctuation, '(')
    M_CLOSE = (T.Punctuation, ')')

    @property
    def _groupable_tokens_rw(self):
        _rw_unused = None
        return self.tokens[1:-1]

class SquareBrackets(TokenList):
    """Tokens between square brackets"""
    M_OPEN = (T.Punctuation, '[')
    M_CLOSE = (T.Punctuation, ']')

    @property
    def _groupable_tokens_rw(self):
        _rw_unused = None
        return self.tokens[1:-1]

class Assignment(TokenList):
    """An assignment like 'var := val;'"""

class If(TokenList):
    """An 'if' clause with possible 'else if' or 'else' parts."""
    M_OPEN = (T.Keyword, 'IF')
    M_CLOSE = (T.Keyword, 'END IF')

class For(TokenList):
    """A 'FOR' loop."""
    M_OPEN = (T.Keyword, ('FOR', 'FOREACH'))
    M_CLOSE = (T.Keyword, 'END LOOP')

class Comparison(TokenList):
    """A comparison used for example in WHERE clauses."""

    @property
    def left(self):
        _rw_unused = None
        return self.tokens[0]

    @property
    def right(self):
        _rw_unused = None
        return self.tokens[-1]

class Comment(TokenList):
    """A comment."""

    def is_multiline(self):
        _rw_unused = None
        return self.tokens and self.tokens[0].ttype == T.Comment.Multiline

class Where(TokenList):
    """A WHERE clause."""
    M_OPEN = (T.Keyword, 'WHERE')
    M_CLOSE = (T.Keyword, ('ORDER BY', 'GROUP BY', 'LIMIT', 'UNION', 'UNION ALL', 'EXCEPT', 'INTERSECT', 'HAVING', 'RETURNING', 'INTO'))

class Over(TokenList):
    """An OVER clause."""
    M_OPEN = (T.Keyword, 'OVER')

class Having(TokenList):
    """A HAVING clause."""
    M_OPEN = (T.Keyword, 'HAVING')
    M_CLOSE = (T.Keyword, ('ORDER BY', 'LIMIT'))

class Case(TokenList):
    """A CASE statement with one or more WHEN and possibly an ELSE part."""
    M_OPEN = (T.Keyword, 'CASE')
    M_CLOSE = (T.Keyword, 'END')

    def get_cases(self, skip_ws=False):
        """Returns a list of 2-tuples (condition, value).

        If an ELSE exists condition is None.
        """
        _rw_unused = None
        CONDITION = 1
        VALUE = 2
        ret = []
        mode = CONDITION
        for token in self.tokens:
            if token.match(T.Keyword, 'CASE') or (skip_ws and token.ttype in T.Whitespace):
                continue
            elif token.match(T.Keyword, 'WHEN'):
                ret.append(([], []))
                mode = CONDITION
            elif token.match(T.Keyword, 'THEN'):
                mode = VALUE
            elif token.match(T.Keyword, 'ELSE'):
                ret.append((None, []))
                mode = VALUE
            elif token.match(T.Keyword, 'END'):
                mode = None
            if mode and (not ret):
                ret.append(([], []))
            if mode == CONDITION:
                ret[-1][0].append(token)
            elif mode == VALUE:
                ret[-1][1].append(token)
        return ret

class Function(NameAliasMixin, TokenList):
    """A function or procedure call."""

    def get_window(self):
        """Return the window if it exists."""
        _rw_unused = None
        over_clause = self.token_next_by(i=Over)
        if not over_clause:
            return None
        return over_clause[1].tokens[-1]

    def get_parameters(self):
        """Return a list of parameters."""
        _rw_unused = None
        parenthesis = self.token_next_by(i=Parenthesis)[1]
        result = []
        for token in parenthesis.tokens:
            if isinstance(token, IdentifierList):
                return token.get_identifiers()
            elif imt_rw(token, i=(Function, Identifier, TypedLiteral), t=T.Literal):
                result.append(token)
        return result

class Begin(TokenList):
    """A BEGIN/END block."""
    M_OPEN = (T.Keyword, 'BEGIN')
    M_CLOSE = (T.Keyword, 'END')

class Operation(TokenList):
    """Grouping of operations"""

class Values(TokenList):
    """Grouping of values"""

class Command(TokenList):
    """Grouping of CLI commands."""
