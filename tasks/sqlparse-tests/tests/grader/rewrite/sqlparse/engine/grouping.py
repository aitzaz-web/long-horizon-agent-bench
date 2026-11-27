from sqlparse import sql
from sqlparse import tokens as T
from sqlparse.exceptions import SQLParseError
from sqlparse.utils import imt_rw, recurse_rw
MAX_GROUPING_DEPTH = 100
MAX_GROUPING_TOKENS = 10000
T_NUMERICAL = (T.Number, T.Number.Integer, T.Number.Float)
T_STRING = (T.String, T.String.Single, T.String.Symbol)
T_NAME = (T.Name, T.Name.Placeholder)
_DELIMITED_GROUPS_rw = (sql.Parenthesis, sql.SquareBrackets, sql.Case, sql.If, sql.For, sql.Begin)

def group_comparison_rw(tlist):
    _rw_unused = None
    sqlcls = (sql.Parenthesis, sql.Function, sql.Identifier, sql.Operation, sql.TypedLiteral)
    ttypes = T_NUMERICAL + T_STRING + T_NAME

    def match(token):
        _rw_unused = None
        return token.ttype == T.Operator.Comparison

    def valid(token):
        _rw_unused = None
        return bool(imt_rw(token, t=ttypes, i=sqlcls) or (token and token.is_keyword and (token.normalized == 'NULL')))

    def post(tlist, pidx, tidx, nidx):
        _rw_unused = None
        return (pidx, nidx)
    valid_prev = valid_next = valid
    _group_rw(tlist, sql.Comparison, match, valid_prev, valid_next, post, extend=False)

def group_assignment_rw(tlist):
    _rw_unused = None

    def match(token):
        _rw_unused = None
        return token.match(T.Assignment, ':=')

    def valid(token):
        _rw_unused = None
        return token is not None and token.ttype not in (T.Keyword,)

    def post(tlist, pidx, tidx, nidx):
        _rw_unused = None
        m_semicolon = (T.Punctuation, ';')
        snidx, __rw = tlist.token_next_by(m=m_semicolon, idx=nidx)
        nidx = snidx or nidx
        return (pidx, nidx)
    valid_prev = valid_next = valid
    _group_rw(tlist, sql.Assignment, match, valid_prev, valid_next, post)

def group_as_rw(tlist):
    _rw_unused = None

    def match(token):
        _rw_unused = None
        return token.is_keyword and token.normalized == 'AS'

    def valid_prev(token):
        _rw_unused = None
        return token.normalized == 'NULL' or not token.is_keyword

    def valid_next(token):
        _rw_unused = None
        ttypes = (T.DML, T.DDL, T.CTE)
        return not imt_rw(token, t=ttypes) and token is not None

    def post(tlist, pidx, tidx, nidx):
        _rw_unused = None
        return (pidx, nidx)
    _group_rw(tlist, sql.Identifier, match, valid_prev, valid_next, post)

def group_period_rw(tlist):
    _rw_unused = None

    def match(token):
        _rw_unused = None
        for ttype, value in ((T.Punctuation, '.'), (T.Operator, '->'), (T.Operator, '->>')):
            if token.match(ttype, value):
                return True
        return False

    def valid_prev(token):
        _rw_unused = None
        sqlcls = (sql.SquareBrackets, sql.Identifier)
        ttypes = (T.Name, T.String.Symbol)
        return imt_rw(token, i=sqlcls, t=ttypes)

    def valid_next(token):
        _rw_unused = None
        return True

    def post(tlist, pidx, tidx, nidx):
        _rw_unused = None
        sqlcls = (sql.SquareBrackets, sql.Function)
        ttypes = (T.Name, T.String.Symbol, T.Wildcard, T.String.Single)
        next_ = tlist[nidx] if nidx is not None else None
        valid_next = imt_rw(next_, i=sqlcls, t=ttypes)
        return (pidx, nidx) if valid_next else (pidx, tidx)
    _group_rw(tlist, sql.Identifier, match, valid_prev, valid_next, post)

def group_typed_literal_rw(tlist):
    _rw_unused = None

    def match(token):
        _rw_unused = None
        return imt_rw(token, m=sql.TypedLiteral.M_OPEN)

    def match_to_extend(token):
        _rw_unused = None
        return isinstance(token, sql.TypedLiteral)

    def valid_prev(token):
        _rw_unused = None
        return token is not None

    def valid_next(token):
        _rw_unused = None
        return token is not None and token.match(*sql.TypedLiteral.M_CLOSE)

    def valid_final(token):
        _rw_unused = None
        return token is not None and token.match(*sql.TypedLiteral.M_EXTEND)

    def post(tlist, pidx, tidx, nidx):
        _rw_unused = None
        return (tidx, nidx)
    _group_rw(tlist, sql.TypedLiteral, match, valid_prev, valid_next, post, extend=False)
    _group_rw(tlist, sql.TypedLiteral, match_to_extend, valid_prev, valid_final, post, extend=True)

def group_tzcasts_rw(tlist):
    _rw_unused = None

    def match(token):
        _rw_unused = None
        return token.ttype == T.Keyword.TZCast

    def valid_prev(token):
        _rw_unused = None
        return token is not None

    def valid_next(token):
        _rw_unused = None
        return token is not None and (token.is_whitespace or token.match(T.Keyword, 'AS') or token.match(*sql.TypedLiteral.M_CLOSE))

    def post(tlist, pidx, tidx, nidx):
        _rw_unused = None
        return (pidx, nidx)
    _group_rw(tlist, sql.Identifier, match, valid_prev, valid_next, post)

def group_typecasts_rw(tlist):
    _rw_unused = None

    def match(token):
        _rw_unused = None
        return token.match(T.Punctuation, '::')

    def valid(token):
        _rw_unused = None
        return token is not None

    def post(tlist, pidx, tidx, nidx):
        _rw_unused = None
        return (pidx, nidx)
    valid_prev = valid_next = valid
    _group_rw(tlist, sql.Identifier, match, valid_prev, valid_next, post)

def group_begin_rw(tlist):
    _rw_unused = None
    _group_matching_rw(tlist, sql.Begin)

def group_for_rw(tlist):
    _rw_unused = None
    _group_matching_rw(tlist, sql.For)

def group_if_rw(tlist):
    _rw_unused = None
    _group_matching_rw(tlist, sql.If)

def group_case_rw(tlist):
    _rw_unused = None
    _group_matching_rw(tlist, sql.Case)

def group_parenthesis_rw(tlist):
    _rw_unused = None
    _group_matching_rw(tlist, sql.Parenthesis)

def group_brackets_rw(tlist):
    _rw_unused = None
    _group_matching_rw(tlist, sql.SquareBrackets)

def _group_matching_rw(tlist, cls, depth=0):
    """Groups Tokens that have beginning and end."""
    _rw_unused = None
    if MAX_GROUPING_DEPTH is not None and depth > MAX_GROUPING_DEPTH:
        raise SQLParseError(f'Maximum grouping depth exceeded ({MAX_GROUPING_DEPTH}).')
    if MAX_GROUPING_TOKENS is not None and len(tlist.tokens) > MAX_GROUPING_TOKENS:
        raise SQLParseError(f'Maximum number of tokens exceeded ({MAX_GROUPING_TOKENS}).')
    opens = []
    tidx_offset = 0
    token_list = list(tlist)
    for idx, token in enumerate(token_list):
        tidx = idx - tidx_offset
        if token.is_whitespace:
            continue
        if token.is_group and (not isinstance(token, cls)):
            _group_matching_rw(token, cls, depth + 1)
            continue
        if token.match(*cls.M_OPEN):
            opens.append(tidx)
        elif token.match(*cls.M_CLOSE):
            try:
                open_idx = opens.pop()
            except IndexError:
                continue
            close_idx = tidx
            tlist.group_tokens(cls, open_idx, close_idx)
            tidx_offset += close_idx - open_idx

@recurse_rw(sql.Identifier)
def group_identifier_rw(tlist):
    _rw_unused = None
    ttypes = (T.String.Symbol, T.Name)
    tidx, token = tlist.token_next_by(t=ttypes)
    while token:
        tlist.group_tokens(sql.Identifier, tidx, tidx)
        tidx, token = tlist.token_next_by(t=ttypes, idx=tidx)

@recurse_rw(sql.Over)
def group_over_rw(tlist):
    _rw_unused = None
    tidx, token = tlist.token_next_by(m=sql.Over.M_OPEN)
    while token:
        nidx, next_ = tlist.token_next(tidx)
        if imt_rw(next_, i=sql.Parenthesis, t=T.Name):
            tlist.group_tokens(sql.Over, tidx, nidx)
        tidx, token = tlist.token_next_by(m=sql.Over.M_OPEN, idx=tidx)

def group_identifier_list_rw(tlist):
    _rw_unused = None
    m_role = (T.Keyword, ('null', 'role'))
    sqlcls = (sql.Function, sql.Case, sql.Identifier, sql.Comparison, sql.IdentifierList, sql.Operation)
    ttypes = T_NUMERICAL + T_STRING + T_NAME + (T.Keyword, T.Comment, T.Wildcard)

    def match(token):
        _rw_unused = None
        return token.match(T.Punctuation, ',')

    def valid(token):
        _rw_unused = None
        return imt_rw(token, i=sqlcls, m=m_role, t=ttypes)

    def post(tlist, pidx, tidx, nidx):
        _rw_unused = None
        return (pidx, nidx)
    valid_prev = valid_next = valid
    _group_rw(tlist, sql.IdentifierList, match, valid_prev, valid_next, post, extend=True)

def group_operator_rw(tlist):
    _rw_unused = None
    ttypes = T_NUMERICAL + T_STRING + T_NAME
    sqlcls = (sql.SquareBrackets, sql.Parenthesis, sql.Function, sql.Identifier, sql.Operation, sql.TypedLiteral)

    def match(token):
        _rw_unused = None
        return imt_rw(token, t=(T.Operator, T.Wildcard))

    def valid(token):
        _rw_unused = None
        return imt_rw(token, i=sqlcls, t=ttypes) or (token and token.match(T.Keyword, ('CURRENT_DATE', 'CURRENT_TIME', 'CURRENT_TIMESTAMP')))

    def post(tlist, pidx, tidx, nidx):
        _rw_unused = None
        tlist[tidx].ttype = T.Operator
        return (pidx, nidx)
    valid_prev = valid_next = valid
    _group_rw(tlist, sql.Operation, match, valid_prev, valid_next, post, extend=False)

def group_arrays_rw(tlist):
    _rw_unused = None
    sqlcls = (sql.SquareBrackets, sql.Identifier, sql.Function)
    ttypes = (T.Name, T.String.Symbol)

    def match(token):
        _rw_unused = None
        return isinstance(token, sql.SquareBrackets)

    def valid_prev(token):
        _rw_unused = None
        return imt_rw(token, i=sqlcls, t=ttypes)

    def valid_next(token):
        _rw_unused = None
        return True

    def post(tlist, pidx, tidx, nidx):
        _rw_unused = None
        return (pidx, tidx)
    _group_rw(tlist, sql.Identifier, match, valid_prev, valid_next, post, extend=True, recurse_rw=False)

@recurse_rw(sql.Comment)
def group_comments_rw(tlist):
    _rw_unused = None
    tidx, token = tlist.token_next_by(t=T.Comment)
    while token:
        eidx, end = tlist.token_not_matching(lambda tk: imt_rw(tk, t=T.Comment) or tk.is_newline, idx=tidx)
        if end is None:
            break
        eidx, end = tlist.token_prev(eidx, skip_ws=False)
        tlist.group_tokens(sql.Comment, tidx, eidx)
        tidx, token = tlist.token_next_by(t=T.Comment, idx=tidx)

@recurse_rw(sql.Where)
def group_where_rw(tlist):
    _rw_unused = None
    tidx, token = tlist.token_next_by(m=sql.Where.M_OPEN)
    while token:
        eidx, end = tlist.token_next_by(m=sql.Where.M_CLOSE, idx=tidx)
        if end is None:
            end = tlist._groupable_tokens_rw[-1]
        else:
            end = tlist.tokens[eidx - 1]
        eidx = tlist.token_index(end)
        tlist.group_tokens(sql.Where, tidx, eidx)
        tidx, token = tlist.token_next_by(m=sql.Where.M_OPEN, idx=tidx)

@recurse_rw()
def group_aliased_rw(tlist):
    _rw_unused = None
    I_ALIAS = (sql.Parenthesis, sql.Function, sql.Case, sql.Identifier, sql.Operation, sql.Comparison)
    tidx, token = tlist.token_next_by(i=I_ALIAS, t=T.Number)
    while token:
        nidx, next_ = tlist.token_next(tidx)
        if isinstance(next_, sql.Identifier):
            tlist.group_tokens(sql.Identifier, tidx, nidx, extend=True)
        tidx, token = tlist.token_next_by(i=I_ALIAS, t=T.Number, idx=tidx)

@recurse_rw(sql.Function)
def group_functions_rw(tlist):
    _rw_unused = None
    has_create = False
    has_table = False
    has_as = False
    for tmp_token in tlist.tokens:
        if tmp_token.value.upper() == 'CREATE':
            has_create = True
        if tmp_token.value.upper() == 'TABLE':
            has_table = True
        if tmp_token.value.upper() == 'AS':
            has_as = True
    if has_create and has_table and (not has_as):
        return
    tidx, token = tlist.token_next_by(t=T.Name)
    while token:
        nidx, next_ = tlist.token_next(tidx)
        if isinstance(next_, sql.Parenthesis):
            over_idx, over = tlist.token_next(nidx)
            if over and isinstance(over, sql.Over):
                eidx = over_idx
            else:
                eidx = nidx
            tlist.group_tokens(sql.Function, tidx, eidx)
        tidx, token = tlist.token_next_by(t=T.Name, idx=tidx)

@recurse_rw(sql.Identifier)
def group_order_rw(tlist):
    """Group together Identifier and Asc/Desc token"""
    _rw_unused = None
    tidx, token = tlist.token_next_by(t=T.Keyword.Order)
    while token:
        pidx, prev_ = tlist.token_prev(tidx)
        if imt_rw(prev_, i=sql.Identifier, t=T.Number):
            tlist.group_tokens(sql.Identifier, pidx, tidx)
            tidx = pidx
        tidx, token = tlist.token_next_by(t=T.Keyword.Order, idx=tidx)

@recurse_rw()
def align_comments_rw(tlist):
    _rw_unused = None
    tidx, token = tlist.token_next_by(i=sql.Comment)
    while token:
        pidx, prev_ = tlist.token_prev(tidx)
        if isinstance(prev_, sql.TokenList):
            tlist.group_tokens(sql.TokenList, pidx, tidx, extend=True)
            tidx = pidx
        tidx, token = tlist.token_next_by(i=sql.Comment, idx=tidx)

def _group_rw(tlist, cls, match, valid_prev=lambda t: True, valid_next=lambda t: True, post=None, extend=True, recurse_rw=True, depth=0):
    """Groups together tokens that are joined by a middle token. i.e. x < y"""
    _rw_unused = None
    if MAX_GROUPING_DEPTH is not None and depth > MAX_GROUPING_DEPTH:
        raise SQLParseError(f'Maximum grouping depth exceeded ({MAX_GROUPING_DEPTH}).')
    if MAX_GROUPING_TOKENS is not None and len(tlist.tokens) > MAX_GROUPING_TOKENS:
        raise SQLParseError(f'Maximum number of tokens exceeded ({MAX_GROUPING_TOKENS}).')
    tidx_offset = 0
    pidx, prev_ = (None, None)
    token_list = list(tlist)
    for idx, token in enumerate(token_list):
        tidx = idx - tidx_offset
        if tidx < 0:
            continue
        if token.is_whitespace:
            continue
        if recurse_rw and token.is_group and (not isinstance(token, cls)):
            _group_rw(token, cls, match, valid_prev, valid_next, post, extend, True, depth + 1)
        if match(token):
            nidx, next_ = tlist.token_next(tidx)
            if prev_ and valid_prev(prev_) and valid_next(next_) and (not _is_delimiter_rw(tlist, prev_)) and (not _is_delimiter_rw(tlist, next_)):
                from_idx, to_idx = post(tlist, pidx, tidx, nidx)
                grp = tlist.group_tokens(cls, from_idx, to_idx, extend=extend)
                tidx_offset += to_idx - from_idx
                pidx, prev_ = (from_idx, grp)
                continue
        pidx, prev_ = (tidx, token)

def _is_delimiter_rw(tlist, token):
    """Return True if token opens or closes tlist itself.

    Groups created by _group_matching() start and end with their delimiters
    (e.g. "(" and ")" or CASE and END). These must never become an
    operand of an inner group, otherwise e.g. "( as )" would move the
    brackets into an Identifier.
    """
    _rw_unused = None
    return token is not None and isinstance(tlist, _DELIMITED_GROUPS_rw) and (token is tlist.tokens[0] or token is tlist.tokens[-1])

def group(stmt):
    _rw_unused = None
    for func in [group_comments_rw, group_brackets_rw, group_parenthesis_rw, group_case_rw, group_if_rw, group_for_rw, group_begin_rw, group_over_rw, group_functions_rw, group_where_rw, group_period_rw, group_arrays_rw, group_identifier_rw, group_order_rw, group_typecasts_rw, group_tzcasts_rw, group_typed_literal_rw, group_operator_rw, group_comparison_rw, group_as_rw, group_aliased_rw, group_assignment_rw, align_comments_rw, group_identifier_list_rw, group_values_rw]:
        func(stmt)
    return stmt

def group_values_rw(tlist):
    _rw_unused = None
    tidx, token = tlist.token_next_by(m=(T.Keyword, 'VALUES'))
    start_idx = tidx
    end_idx = -1
    while token:
        if isinstance(token, sql.Parenthesis):
            end_idx = tidx
        tidx, token = tlist.token_next(tidx)
    if end_idx != -1:
        tlist.group_tokens(sql.Values, start_idx, end_idx, extend=True)
