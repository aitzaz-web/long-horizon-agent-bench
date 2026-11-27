"""A small SQL linter built on top of the sqlparse token stream."""

from dataclasses import dataclass

from sqlparse import tokens as T

RULE_CODES = ('SP001', 'SP002', 'SP003', 'SP004', 'SP005')

_MESSAGES = {
    'SP001': 'Avoid SELECT *; list the columns explicitly',
    'SP003': 'Comparison with NULL is never true; '
             'use IS NULL or IS NOT NULL',
    'SP004': 'Implicit comma join; use an explicit JOIN',
}

_FROM_END = {'WHERE', 'GROUP BY', 'HAVING', 'ORDER BY', 'LIMIT', 'OFFSET',
             'UNION', 'UNION ALL', 'INTERSECT', 'EXCEPT', 'RETURNING',
             'WINDOW'}


@dataclass(frozen=True)
class Diagnostic:
    code: str
    message: str
    line: int
    column: int
    statement: int

    def __str__(self):
        return f'{self.line}:{self.column}: {self.code} {self.message}'


class _Tok:
    __slots__ = ('value', 'ttype', 'line', 'col', 'kw', 'depth')


def _is_ws_or_comment(ttype):
    return ttype in T.Whitespace or ttype in T.Comment


def _parse_codes(codes, what):
    if codes is None:
        return None
    codes = list(codes)
    for c in codes:
        if c not in RULE_CODES:
            raise ValueError(f'Unknown rule code in {what}: {c!r}')
    return codes


def lint(sql, select=None, ignore=None):
    from sqlparse import parse

    select = _parse_codes(select, 'select')
    ignore = _parse_codes(ignore, 'ignore')
    active = set(RULE_CODES if select is None else select)
    active -= set(ignore or ())

    noqa = {}  # line -> None (everything) or set of codes
    diags = []
    line, col = 1, 1
    index = 0
    for stmt in parse(sql):
        toks = []
        for t in stmt.flatten():
            tk = _Tok()
            tk.value, tk.ttype, tk.line, tk.col = t.value, t.ttype, line, col
            tk.kw = None
            if t.ttype in T.Keyword:
                tk.kw = ' '.join(t.value.upper().split())
            toks.append(tk)
            if t.ttype in T.Comment and t.value.startswith('--'):
                body = t.value[2:].strip()
                low = body.lower()
                if low == 'noqa':
                    noqa[line] = None
                elif low.startswith('noqa:'):
                    if line not in noqa or noqa[line] is not None:
                        cs = {c.strip().upper()
                              for c in body[5:].split(',') if c.strip()}
                        noqa.setdefault(line, set()).update(cs)
            nl = t.value.count('\n')
            if nl:
                line += nl
                col = len(t.value) - t.value.rfind('\n')
            else:
                col += len(t.value)

        sig = [t for t in toks if not _is_ws_or_comment(t.ttype)]
        if all(t.value == ';' for t in sig):
            continue
        n = index
        index += 1
        _check(sig, n, active, diags)

    out = []
    for d in diags:
        if d.line in noqa:
            codes = noqa[d.line]
            if codes is None or d.code in codes:
                continue
        out.append(d)
    out.sort(key=lambda d: (d.line, d.column, d.code))
    return out


def _check(sig, n, active, diags):
    def add(code, tok, msg=None):
        diags.append(Diagnostic(code, msg or _MESSAGES[code],
                                tok.line, tok.col, n))

    depth = 0
    for t in sig:
        if t.ttype in T.Punctuation and t.value == '(':
            t.depth = depth
            depth += 1
        elif t.ttype in T.Punctuation and t.value == ')':
            depth = max(depth - 1, 0)
            t.depth = depth
        else:
            t.depth = depth

    def is_p(t, v):
        return t.ttype in T.Punctuation and t.value == v

    first = sig[0] if sig else None

    # SP001
    if 'SP001' in active:
        stack = [False]
        for i, t in enumerate(sig):
            if is_p(t, '('):
                stack.append(False)
            elif is_p(t, ')'):
                if len(stack) > 1:
                    stack.pop()
            elif t.kw == 'SELECT':
                stack[-1] = True
            elif t.kw in ('FROM', 'INTO'):
                stack[-1] = False
            elif (t.value == '*' and t.ttype not in T.Literal and i
                  and stack[-1]):
                p = sig[i - 1]
                if (p.kw in ('SELECT', 'DISTINCT', 'ALL')
                        or p.value in (',', '.')
                        and p.ttype in T.Punctuation):
                    add('SP001', t)

    # SP002
    if 'SP002' in active and first is not None \
            and first.kw in ('UPDATE', 'DELETE'):
        if not any(t.kw == 'WHERE' and t.depth == 0 for t in sig):
            add('SP002', first,
                f'{first.kw} without WHERE clause affects every row')

    # SP003
    if 'SP003' in active:
        is_update = first is not None and first.kw == 'UPDATE'
        in_set = False
        for i, t in enumerate(sig):
            if t.depth == 0 and t.kw:
                if t.kw == 'SET':
                    in_set = True
                elif t.kw in ('WHERE', 'FROM', 'RETURNING'):
                    in_set = False
            if t.ttype in T.Operator.Comparison \
                    and t.value in ('=', '<>', '!='):
                if is_update and in_set and t.depth == 0 and t.value == '=':
                    continue
                prev = sig[i - 1] if i else None
                nxt = sig[i + 1] if i + 1 < len(sig) else None
                if (prev is not None and prev.kw == 'NULL') or \
                        (nxt is not None and nxt.kw == 'NULL'):
                    add('SP003', t)

    # SP004
    if 'SP004' in active:
        def starts_from(i):
            return sig[i].kw == 'FROM' and not (
                i and sig[i - 1].kw == 'DISTINCT')
        for i, t in enumerate(sig):
            if not starts_from(i):
                continue
            d = t.depth
            for j in range(i + 1, len(sig)):
                u = sig[j]
                if u.depth < d:
                    break
                if u.depth > d:
                    continue
                if is_p(u, ';'):
                    break
                if u.kw in _FROM_END or starts_from(j):
                    break
                if is_p(u, ','):
                    add('SP004', u)
                    break

    # SP005
    if 'SP005' in active:
        expected = None
        for t in sig:
            if t.kw is None:
                continue
            v = t.value
            if v == v.upper():
                case = 'upper'
            elif v == v.lower():
                case = 'lower'
            else:
                case = 'mixed'
            if expected is None:
                expected = case if case != 'mixed' else 'upper'
            if case != expected:
                add('SP005', t,
                    f"Keyword '{v}' should be {expected}case")
