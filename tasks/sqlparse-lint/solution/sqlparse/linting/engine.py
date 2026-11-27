"""Run rules over SQL text, apply selection and noqa suppression."""

from sqlparse import tokens as T
from sqlparse.linting.diagnostic import Diagnostic
from sqlparse.linting.rules import RULES
from sqlparse.linting.source import Source


def _validate(codes, label):
    codes = list(codes)
    for code in codes:
        if code not in RULES:
            raise ValueError(f'Unknown rule code in {label}: {code}')
    return codes


def active_rules(select=None, ignore=None):
    codes = list(RULES)
    if select is not None:
        selected = set(_validate(select, 'select'))
        codes = [c for c in codes if c in selected]
    if ignore is not None:
        ignored = set(_validate(ignore, 'ignore'))
        codes = [c for c in codes if c not in ignored]
    return codes


def _noqa_by_line(source):
    """Map line -> None (suppress all) or set of codes to suppress."""
    result = {}
    for tok in source.all_toks:
        if tok.ttype not in T.Comment.Single or not tok.value.startswith('--'):
            continue
        body = tok.value[2:].strip()
        low = body.lower()
        line, _ = source.position(tok.offset)
        if low == 'noqa':
            result[line] = None
        elif low.startswith('noqa:'):
            codes = {c.strip().upper() for c in body[5:].split(',')
                     if c.strip()}
            if result.get(line, set()) is not None:
                result[line] = result.get(line, set()) | codes
    return result


def lint(sql, select=None, ignore=None):
    codes = active_rules(select, ignore)
    source = Source(sql)
    noqa = _noqa_by_line(source)
    found = []
    for stmt in source.statements:
        for code in codes:
            for tok, message in RULES[code](stmt):
                line, column = source.position(tok.offset)
                if line in noqa and (noqa[line] is None or code in noqa[line]):
                    continue
                found.append(Diagnostic(code, message, line, column,
                                        stmt.index))
    found.sort(key=lambda d: (d.line, d.column, d.code))
    return found
