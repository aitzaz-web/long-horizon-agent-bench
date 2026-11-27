"""Turn SQL text into per-statement token records with positions."""

import bisect

import sqlparse
from sqlparse import tokens as T


class Tok:
    """A flattened leaf token with its absolute offset and paren depth."""

    __slots__ = ('ttype', 'value', 'offset', 'depth', 'kw')

    def __init__(self, ttype, value, offset, depth):
        self.ttype = ttype
        self.value = value
        self.offset = offset
        self.depth = depth
        # Normalised keyword name ("GROUP BY"), or None for non-keywords.
        self.kw = (' '.join(value.upper().split())
                   if ttype in T.Keyword else None)

    @property
    def is_comment(self):
        return self.ttype in T.Comment

    @property
    def is_whitespace(self):
        return self.ttype in T.Whitespace or self.ttype in T.Newline \
            or self.ttype in T.Text.Whitespace

    @property
    def significant(self):
        return not (self.is_comment or self.is_whitespace)

    def is_punct(self, char):
        return self.ttype in T.Punctuation and self.value == char


class Statement:
    """Tokens of one statement; ``sig`` holds only significant tokens."""

    def __init__(self, index, toks):
        self.index = index
        self.toks = toks
        self.sig = [t for t in toks if t.significant]

    @property
    def first(self):
        return self.sig[0] if self.sig else None


class Source:
    """Parsed input: statements plus offset -> (line, column) mapping."""

    def __init__(self, sql):
        self.sql = sql
        self._line_starts = [0] + [
            i + 1 for i, ch in enumerate(sql) if ch == '\n']
        self.statements = []   # non-empty statements only
        self.all_toks = []     # every token, including empty statements
        offset = 0
        for stmt in sqlparse.parse(sql):
            toks = []
            depth = 0
            for leaf in stmt.flatten():
                if leaf.ttype in T.Punctuation and leaf.value == ')':
                    depth = max(depth - 1, 0)
                tok = Tok(leaf.ttype, leaf.value, offset, depth)
                if leaf.ttype in T.Punctuation and leaf.value == '(':
                    depth += 1
                toks.append(tok)
                offset += len(leaf.value)
            self.all_toks.extend(toks)
            if not all(t.is_whitespace or t.is_comment or t.is_punct(';')
                       for t in toks):
                self.statements.append(Statement(len(self.statements), toks))

    def position(self, offset):
        """Return the 1-based (line, column) of an absolute offset."""
        line = bisect.bisect_right(self._line_starts, offset)
        return line, offset - self._line_starts[line - 1] + 1
