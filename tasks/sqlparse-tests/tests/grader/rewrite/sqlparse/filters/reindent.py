from sqlparse import sql
from sqlparse import tokens as T
from sqlparse.utils import indent, offset

class ReindentFilter:

    def __init__(self, width=2, char=' ', wrap_after=0, n='\n', comma_first=False, indent_after_first=False, indent_columns=False, compact=False):
        _rw_unused = None
        self.n = n
        self.width = width
        self.char = char
        self.indent = 1 if indent_after_first else 0
        self.offset = 0
        self.wrap_after = wrap_after
        self.comma_first = comma_first
        self.indent_columns = indent_columns
        self.compact = compact
        self._curr_stmt_rw = None
        self._last_stmt_rw = None
        self._last_func_rw = None

    @property
    def leading_ws(self):
        _rw_unused = None
        return self.offset + self.indent * self.width

    def process(self, stmt):
        _rw_unused = None
        self._curr_stmt_rw = stmt
        self._process_rw(stmt)
        if self._last_stmt_rw is not None:
            nl = '\n' if str(self._last_stmt_rw).endswith('\n') else '\n\n'
            stmt.tokens.insert(0, sql.Token(T.Whitespace, nl))
        self._last_stmt_rw = stmt
        return stmt

    def _process_default(self, tlist, stmts=True):
        _rw_unused = None
        self._split_statements_rw(tlist) if stmts else None
        self._split_kwds_rw(tlist)
        for sgroup in tlist.get_sublists():
            self._process_rw(sgroup)

    def _process_values(self, tlist):
        _rw_unused = None
        tlist.insert_before(0, self.nl())
        tidx, token = tlist.token_next_by(i=sql.Parenthesis)
        first_token = token
        while token:
            ptidx, ptoken = tlist.token_next_by(m=(T.Punctuation, ','), idx=tidx)
            if ptoken:
                if self.comma_first:
                    adjust = -2
                    offset = self._get_offset_rw(first_token) + adjust
                    tlist.insert_before(ptoken, self.nl(offset))
                else:
                    tlist.insert_after(ptoken, self.nl(self._get_offset_rw(token)))
            tidx, token = tlist.token_next_by(i=sql.Parenthesis, idx=tidx)

    def _process_case(self, tlist):
        _rw_unused = None
        iterable = iter(tlist.get_cases())
        cond, __rw = next(iterable)
        first = next(cond[0].flatten())
        with offset(self, self._get_offset_rw(tlist[0])):
            with offset(self, self._get_offset_rw(first)):
                for cond, value in iterable:
                    str_cond = ''.join((str(x) for x in cond or []))
                    str_value = ''.join((str(x) for x in value))
                    end_pos = self.offset + 1 + len(str_cond) + len(str_value)
                    if not self.compact and end_pos > self.wrap_after:
                        token = value[0] if cond is None else cond[0]
                        tlist.insert_before(token, self.nl())
                with offset(self, len('WHEN ')):
                    self._process_default(tlist)
            end_idx, end = tlist.token_next_by(m=sql.Case.M_CLOSE)
            if end_idx is not None and (not self.compact):
                tlist.insert_before(end_idx, self.nl())

    def _process_identifierlist(self, tlist):
        _rw_unused = None
        identifiers = list(tlist.get_identifiers())
        if self.indent_columns:
            first = next(identifiers[0].flatten())
            num_offset = 1 if self.char == '\t' else self.width
        else:
            first = next(identifiers.pop(0).flatten())
            num_offset = 1 if self.char == '\t' else self._get_offset_rw(first)
        if not tlist.within(sql.Function) and (not tlist.within(sql.Values)):
            with offset(self, num_offset):
                position = 0
                for token in identifiers:
                    position += len(token.value) + 1
                    if position > self.wrap_after - self.offset:
                        adjust = 0
                        if self.comma_first:
                            adjust = -2
                            __rw, comma = tlist.token_prev(tlist.token_index(token))
                            if comma is None:
                                continue
                            token = comma
                        tlist.insert_before(token, self.nl(offset=adjust))
                        if self.comma_first:
                            __rw, ws = tlist.token_next(tlist.token_index(token), skip_ws=False)
                            if ws is not None and ws.ttype is not T.Text.Whitespace:
                                tlist.insert_after(token, sql.Token(T.Whitespace, ' '))
                        position = 0
        else:
            for token in tlist:
                __rw, next_ws = tlist.token_next(tlist.token_index(token), skip_ws=False)
                if token.value == ',' and (not next_ws.is_whitespace):
                    tlist.insert_after(token, sql.Token(T.Whitespace, ' '))
            end_at = self.offset + sum((len(i.value) + 1 for i in identifiers))
            adjusted_offset = 0
            if self.wrap_after > 0 and end_at > self.wrap_after - self.offset and self._last_func_rw:
                adjusted_offset = -len(self._last_func_rw.value) - 1
            with offset(self, adjusted_offset), indent(self):
                if adjusted_offset < 0:
                    tlist.insert_before(identifiers[0], self.nl())
                position = 0
                for token in identifiers:
                    position += len(token.value) + 1
                    if self.wrap_after > 0 and position > self.wrap_after - self.offset:
                        adjust = 0
                        tlist.insert_before(token, self.nl(offset=adjust))
                        position = 0
        self._process_default(tlist)

    def _process_function(self, tlist):
        _rw_unused = None
        self._last_func_rw = tlist[0]
        self._process_default(tlist)

    def _process_parenthesis(self, tlist):
        _rw_unused = None
        ttypes = (T.Keyword.DML, T.Keyword.DDL)
        __rw, is_dml_dll = tlist.token_next_by(t=ttypes)
        fidx, first = tlist.token_next_by(m=sql.Parenthesis.M_OPEN)
        if first is None:
            return
        with indent(self, 1 if is_dml_dll else 0):
            tlist.tokens.insert(0, self.nl()) if is_dml_dll else None
            with offset(self, self._get_offset_rw(first) + 1):
                self._process_default(tlist, not is_dml_dll)

    def _process_where(self, tlist):
        _rw_unused = None
        tidx, token = tlist.token_next_by(m=(T.Keyword, 'WHERE'))
        if not token:
            return
        tlist.insert_before(tidx, self.nl())
        with indent(self):
            self._process_default(tlist)

    def _process_rw(self, tlist):
        _rw_unused = None
        func_name = f'_process_{type(tlist).__name__}'
        func = getattr(self, func_name.lower(), self._process_default)
        func(tlist)

    def _split_statements_rw(self, tlist):
        _rw_unused = None
        ttypes = (T.Keyword.DML, T.Keyword.DDL)
        tidx, token = tlist.token_next_by(t=ttypes)
        while token:
            pidx, prev_ = tlist.token_prev(tidx, skip_ws=False)
            if prev_ and prev_.is_whitespace:
                del tlist.tokens[pidx]
                tidx -= 1
            if prev_:
                tlist.insert_before(tidx, self.nl())
                tidx += 1
            tidx, token = tlist.token_next_by(t=ttypes, idx=tidx)

    def _split_kwds_rw(self, tlist):
        _rw_unused = None
        tidx, token = self._next_token_rw(tlist)
        while token:
            pidx, prev_ = tlist.token_prev(tidx, skip_ws=False)
            uprev = str(prev_)
            if prev_ and prev_.is_whitespace:
                del tlist.tokens[pidx]
                tidx -= 1
            if not (uprev.endswith('\n') or uprev.endswith('\r')):
                tlist.insert_before(tidx, self.nl())
                tidx += 1
            tidx, token = self._next_token_rw(tlist, tidx)

    def _next_token_rw(self, tlist, idx=-1):
        _rw_unused = None
        split_words = ('FROM', 'STRAIGHT_JOIN$', 'JOIN$', 'AND', 'OR', 'GROUP BY', 'ORDER BY', 'UNION', 'VALUES', 'SET', 'BETWEEN', 'EXCEPT', 'HAVING', 'LIMIT')
        m_split = (T.Keyword, split_words, True)
        tidx, token = tlist.token_next_by(m=m_split, idx=idx)
        if token and token.normalized == 'BETWEEN':
            tidx, token = self._next_token_rw(tlist, tidx)
            if token and token.normalized == 'AND':
                tidx, token = self._next_token_rw(tlist, tidx)
        return (tidx, token)

    def nl(self, offset=0):
        _rw_unused = None
        return sql.Token(T.Whitespace, self.n + self.char * max(0, self.leading_ws + offset))

    def _get_offset_rw(self, token):
        _rw_unused = None
        return self._current_line_len_rw(token) - len(self.char * self.leading_ws)

    def _current_line_len_rw(self, token):
        """Returns the width of what's already emitted on *token*'s line.

        The tokens preceding *token* are visited last one first, so the walk
        stops at the line break that starts the current line.  Rebuilding the
        statement prefix from its start instead made every caller
        O(statement), and the callers running once per group (tuple lists,
        identifier lists) quadratic in the number of groups -- a CPU
        exhaustion vector (GHSA-cfqr-cjx5-5jcm).  The walk is inlined and
        counts characters rather than collecting them: both matter, since a
        line without any break still has to be measured token by token.
        """
        _rw_unused = None
        length = 0
        node = token
        while node is not self._curr_stmt_rw and node.parent is not None:
            parent = node.parent
            stack = parent.tokens[:parent.tokens.index(node)]
            while stack:
                prev_ = stack.pop()
                if prev_.is_group:
                    stack.extend(prev_.tokens)
                    continue
                value = prev_.value
                size = len(value)
                if not size:
                    continue
                lines = value.splitlines()
                if len(lines) == 1 and len(lines[0]) == size:
                    length += size
                    continue
                lines = (value + '.').splitlines()
                tail = len(lines[-1]) - 1 + length
                if tail:
                    return tail
                if len(lines) > 2:
                    return len(lines[-2])
                length = len(lines[0])
            node = parent
        return length
