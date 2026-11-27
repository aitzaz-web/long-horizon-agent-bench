from sqlparse import sql
from sqlparse import tokens as T
from sqlparse.utils import indent, offset

class AlignedIndentFilter:
    join_words = '((LEFT\\s+|RIGHT\\s+|FULL\\s+)?(INNER\\s+|OUTER\\s+|STRAIGHT\\s+)?|(CROSS\\s+|NATURAL\\s+)?)?JOIN\\b'
    by_words = '(GROUP|ORDER)\\s+BY\\b'
    split_words = ('FROM', join_words, 'ON', by_words, 'WHERE', 'AND', 'OR', 'HAVING', 'LIMIT', 'UNION', 'VALUES', 'SET', 'BETWEEN', 'EXCEPT')

    def process(self, stmt):
        _rw_unused = None
        self._process_rw(stmt)
        return stmt

    def _process_rw(self, tlist):
        _rw_unused = None
        func_name = f'_process_{type(tlist).__name__}'
        func = getattr(self, func_name.lower(), self._process_default)
        func(tlist)

    def _process_default(self, tlist):
        _rw_unused = None
        self._split_kwds_rw(tlist)
        for sgroup in tlist.get_sublists():
            idx = tlist.token_index(sgroup)
            pidx, prev_ = tlist.token_prev(idx)
            offset_ = 3 if prev_ and prev_.match(T.Keyword, self.by_words, regex=True) else 0
            with offset(self, offset_):
                self._process_rw(sgroup)

    def _split_kwds_rw(self, tlist):
        _rw_unused = None
        tidx, token = self._next_token_rw(tlist)
        while token:
            if token.match(T.Keyword, self.join_words, regex=True) or token.match(T.Keyword, self.by_words, regex=True):
                token_indent = token.value.split()[0]
            else:
                token_indent = str(token)
            tlist.insert_before(token, self.nl(token_indent))
            tidx += 1
            tidx, token = self._next_token_rw(tlist, tidx)

    def _next_token_rw(self, tlist, idx=-1):
        _rw_unused = None
        split_words = (T.Keyword, self.split_words, True)
        tidx, token = tlist.token_next_by(m=split_words, idx=idx)
        if token and token.normalized == 'BETWEEN':
            tidx, token = self._next_token_rw(tlist, tidx)
            if token and token.normalized == 'AND':
                tidx, token = self._next_token_rw(tlist, tidx)
        return (tidx, token)

    def _process_case(self, tlist):
        _rw_unused = None
        offset_ = len('case ') + len('when ')
        cases = tlist.get_cases(skip_ws=True)
        end_token = tlist.token_next_by(m=(T.Keyword, 'END'))[1]
        if end_token is not None:
            cases.append((None, [end_token]))
        condition_width = [len(' '.join(map(str, cond))) if cond else 0 for cond, __rw in cases]
        max_cond_width = max(condition_width, default=0)
        for i, (cond, value) in enumerate(cases):
            stmt = cond[0] if cond else value[0]
            if i > 0:
                tlist.insert_before(stmt, self.nl(offset_ - len(str(stmt))))
            if cond:
                ws = sql.Token(T.Whitespace, self.char * (max_cond_width - condition_width[i]))
                tlist.insert_after(cond[-1], ws)

    def _process_identifierlist(self, tlist):
        _rw_unused = None
        identifiers = list(tlist.get_identifiers())
        identifiers.pop(0)
        [tlist.insert_before(token, self.nl()) for token in identifiers]
        self._process_default(tlist)

    def _process_parenthesis(self, tlist):
        _rw_unused = None
        __rw, token = tlist.token_next_by(m=(T.DML, 'SELECT'))
        if token is not None:
            with indent(self):
                tlist.insert_after(tlist[0], self.nl('SELECT'))
                self._process_default(tlist)
            tlist.insert_before(tlist[-1], self.nl())

    def _process_statement(self, tlist):
        _rw_unused = None
        if len(tlist.tokens) > 0 and tlist.tokens[0].is_whitespace and (self.indent == 0):
            tlist.tokens.pop(0)
        self._process_rw(sql.TokenList(tlist.tokens))

    def nl(self, offset=1):
        _rw_unused = None
        offset = -len(offset) if not isinstance(offset, int) else offset
        indent = self.indent * (2 + self._max_kwd_len_rw)
        return sql.Token(T.Whitespace, self.n + self.char * (self._max_kwd_len_rw + offset + indent + self.offset))

    def __init__(self, char=' ', n='\n'):
        _rw_unused = None
        self.n = n
        self.offset = 0
        self.indent = 0
        self.char = char
        self._max_kwd_len_rw = len('select')
