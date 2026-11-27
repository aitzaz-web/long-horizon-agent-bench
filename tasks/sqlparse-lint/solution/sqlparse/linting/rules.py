"""The five lint rules. Each rule yields ``(token, message)`` pairs."""

from sqlparse import tokens as T

FROM_CLAUSE_END = {
    'WHERE', 'GROUP BY', 'HAVING', 'ORDER BY', 'LIMIT', 'OFFSET',
    'INTERSECT', 'EXCEPT', 'RETURNING', 'WINDOW', 'FROM',
}


def _frames(stmt):
    """Yield (index, token) over significant tokens with a frame id.

    A frame identifies "the same enclosing parentheses": every '(' opens a
    new frame whose id is the index of that '(' token.
    """
    stack = [-1]
    for i, tok in enumerate(stmt.sig):
        if tok.is_punct(')') and len(stack) > 1:
            stack.pop()
            yield i, tok, stack[-1]
            continue
        yield i, tok, stack[-1]
        if tok.is_punct('('):
            stack.append(i)


def select_star(stmt):
    msg = 'Avoid SELECT *; list the columns explicitly'
    in_select = {}  # frame -> True while inside a SELECT list
    prev = None
    for _, tok, frame in _frames(stmt):
        if tok.kw == 'SELECT':
            in_select[frame] = True
        elif tok.kw in ('FROM', 'INTO'):
            in_select[frame] = False
        elif tok.value == '*' and in_select.get(frame) and prev is not None:
            if (prev.kw in ('SELECT', 'DISTINCT', 'ALL')
                    or prev.is_punct(',') or prev.is_punct('.')):
                yield tok, msg
        prev = tok


def missing_where(stmt):
    first = stmt.first
    if first is None or first.kw not in ('UPDATE', 'DELETE'):
        return
    if any(t.kw == 'WHERE' and t.depth == 0 for t in stmt.sig):
        return
    yield first, f'{first.kw} without WHERE clause affects every row'


def null_comparison(stmt):
    msg = 'Comparison with NULL is never true; use IS NULL or IS NOT NULL'
    sig = stmt.sig
    is_update = stmt.first is not None and stmt.first.kw == 'UPDATE'
    in_set = False
    for i, tok in enumerate(sig):
        if is_update and tok.depth == 0:
            if tok.kw == 'SET':
                in_set = True
            elif tok.kw in ('WHERE', 'FROM', 'RETURNING'):
                in_set = False
        if not (tok.ttype in T.Operator.Comparison
                and tok.value in ('=', '<>', '!=')):
            continue
        if in_set and tok.depth == 0 and tok.value == '=':
            continue
        before = sig[i - 1] if i > 0 else None
        after = sig[i + 1] if i + 1 < len(sig) else None
        if (before is not None and before.kw == 'NULL') or \
                (after is not None and after.kw == 'NULL'):
            yield tok, msg


def implicit_join(stmt):
    msg = 'Implicit comma join; use an explicit JOIN'
    open_clause = {}  # frame -> 'open' | 'reported'
    prev = None
    for _, tok, frame in _frames(stmt):
        # A ')' is yielded in the outer frame, so the inner frame's clause
        # simply stops receiving tokens: it ends at the closing paren.
        kw = tok.kw
        distinct_from = (kw == 'FROM' and prev is not None
                         and prev.kw == 'DISTINCT')
        if kw is not None and not distinct_from and (
                kw in FROM_CLAUSE_END or kw.startswith('UNION')):
            open_clause.pop(frame, None)
            if kw == 'FROM':
                open_clause[frame] = 'open'
        elif tok.is_punct(';'):
            open_clause.pop(frame, None)
        elif tok.is_punct(',') and open_clause.get(frame) == 'open':
            open_clause[frame] = 'reported'
            yield tok, msg
        prev = tok


def keyword_case(stmt):
    keywords = [t for t in stmt.toks if t.kw is not None]
    if not keywords:
        return

    def case(value):
        if value == value.upper():
            return 'uppercase'
        if value == value.lower():
            return 'lowercase'
        return 'mixed'

    expected = case(keywords[0].value)
    if expected == 'mixed':
        expected = 'uppercase'
    for tok in keywords:
        if case(tok.value) != expected:
            yield tok, f"Keyword '{tok.value}' should be {expected}"


RULES = {
    'SP001': select_star,
    'SP002': missing_where,
    'SP003': null_comparison,
    'SP004': implicit_join,
    'SP005': keyword_case,
}
