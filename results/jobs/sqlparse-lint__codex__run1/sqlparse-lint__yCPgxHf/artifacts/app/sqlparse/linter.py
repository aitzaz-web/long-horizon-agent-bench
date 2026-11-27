"""Token-based SQL lint diagnostics."""
from bisect import bisect_right
from dataclasses import dataclass

from sqlparse import tokens as T

CODES = frozenset(f'SP00{i}' for i in range(1, 6))


@dataclass
class Diagnostic:
    code: str
    message: str
    line: int
    column: int
    statement: int

    def __str__(self):
        return f'{self.line}:{self.column}: {self.code} {self.message}'


def _rules(select, ignore):
    selected = CODES.copy() if select is None else set(select)
    ignored = set() if ignore is None else set(ignore)
    for code in selected | ignored:
        if code not in CODES:
            raise ValueError(f'Unknown rule code: {code}')
    return selected - ignored


def lint(sql, select=None, ignore=None):  # noqa: C901
    """Return diagnostics for SQL, optionally selecting or ignoring rule codes."""
    from sqlparse import parse

    enabled = _rules(select, ignore)
    starts = [0] + [i + 1 for i, ch in enumerate(sql) if ch == '\n']
    result = []
    suppression = {}
    offset = 0
    statement_index = 0
    for statement in parse(sql):
        significant = []
        for token in statement.flatten():
            # Locate tokens in the original text, including any skipped gaps.
            pos = sql.find(token.value, offset)
            if pos < 0:
                pos = offset
            offset = pos + len(token.value)
            line = bisect_right(starts, pos)
            if token.ttype in T.Comment:
                if token.value.startswith('--'):
                    body = token.value[2:].strip()
                    if body.lower() == 'noqa':
                        suppression[line] = None
                    elif body.lower().startswith('noqa:'):
                        codes = {c.strip().upper() for c in body[5:].split(',')}
                        if line not in suppression:
                            suppression[line] = codes
                        elif suppression[line] is not None:
                            suppression[line].update(codes)
                continue
            if not token.is_whitespace:
                significant.append((token, pos))
        if not any(t.value != ';' for t, _ in significant):
            continue

        def report(code, message, i, significant=significant,
                   statement_index=statement_index):
            if code in enabled:
                pos = significant[i][1]
                line = bisect_right(starts, pos)
                result.append(Diagnostic(code, message, line,
                                         pos - starts[line - 1] + 1,
                                         statement_index))

        words = [' '.join(t.value.upper().split()) if t.ttype in T.Keyword
                 else '' for t, _ in significant]
        first = words[0]
        frames = [{}]
        depth = 0
        depths = []
        expected = None
        assignment = False
        for i, (token, _) in enumerate(significant):
            value = token.value
            word = words[i]
            if token.match(T.Punctuation, ')'):
                if depth:
                    frames.pop()
                    depth -= 1
            depths.append(depth)
            frame = frames[-1]
            previous = significant[i - 1][0] if i else None
            prevword = words[i - 1] if i else ''
            is_from = word == 'FROM' and prevword != 'DISTINCT'
            if (value == ';' or is_from or word in {
                    'WHERE', 'GROUP BY', 'HAVING', 'ORDER BY', 'LIMIT',
                    'OFFSET', 'INTERSECT', 'EXCEPT', 'RETURNING', 'WINDOW'}
                    or word == 'UNION' or word.startswith('UNION ')):
                frame.pop('from', None)
            if is_from:
                frame['from'] = False
            if token.match(T.Punctuation, ',') and frame.get('from') is False:
                report('SP004', 'Implicit comma join; use an explicit JOIN', i)
                frame['from'] = True
            if word == 'SELECT':
                frame['select'] = i
            elif word in {'FROM', 'INTO'}:
                frame.pop('select', None)
            if (value == '*' and 'select' in frame and previous is not None
                    and (i - 1 == frame['select'] or prevword in {'DISTINCT', 'ALL'}
                         or previous.match(T.Punctuation, (',', '.')))):
                report('SP001', 'Avoid SELECT *; list the columns explicitly', i)
            if first == 'UPDATE' and depth == 0:
                if word == 'SET':
                    assignment = True
                elif word in {'WHERE', 'FROM', 'RETURNING'}:
                    assignment = False
            if (value in {'=', '<>', '!='}
                    and (prevword == 'NULL' or
                         (i + 1 < len(words) and words[i + 1] == 'NULL'))
                    and not (value == '=' and depth == 0 and assignment)):
                report('SP003', 'Comparison with NULL is never true; use IS NULL or IS NOT NULL', i)
            if word:
                case = ('uppercase' if value == value.upper() else
                        'lowercase' if value == value.lower() else 'mixed')
                if expected is None:
                    expected = case if case != 'mixed' else 'uppercase'
                if case != expected:
                    report('SP005', f"Keyword '{value}' should be {expected}", i)
            if token.match(T.Punctuation, '('):
                frames.append({})
                depth += 1
        if first in {'UPDATE', 'DELETE'} and not any(
                w == 'WHERE' and d == 0 for w, d in zip(words, depths, strict=True)):
            report('SP002', f'{first} without WHERE clause affects every row', 0)
        statement_index += 1
    return sorted((d for d in result if d.line not in suppression or
                   (suppression[d.line] is not None and
                    d.code not in suppression[d.line])),
                  key=lambda d: (d.line, d.column, d.code))
