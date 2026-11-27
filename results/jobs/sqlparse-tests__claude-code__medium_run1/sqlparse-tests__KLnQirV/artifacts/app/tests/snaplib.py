import sqlparse
from sqlparse import sql, tokens as T
from sqlparse.lexer import tokenize


def safe(f, *a, **k):
    try:
        r = f(*a, **k)
    except Exception as e:  # noqa
        return 'ERR:' + type(e).__name__
    return r


def sx(x):
    if x is None:
        return None
    if isinstance(x, list):
        return [sx(i) for i in x]
    if isinstance(x, tuple):
        return [sx(i) for i in x]
    if isinstance(x, sql.Token):
        return type(x).__name__ + ':' + str(x)
    return x if isinstance(x, (str, int, bool, float)) else str(x)


def node_info(t):
    d = {}
    if isinstance(t, sql.TokenList):
        d['name'] = safe(t.get_name)
        d['real'] = safe(t.get_real_name)
        d['parent_name'] = safe(t.get_parent_name)
        d['alias'] = safe(t.get_alias)
        d['has_alias'] = safe(t.has_alias)
        d['first'] = sx(safe(t.token_first))
        d['first_cm'] = sx(safe(t.token_first, skip_ws=False, skip_cm=True))
        d['nsub'] = len(list(t.get_sublists()))
    if isinstance(t, sql.Statement):
        d['type'] = t.get_type()
    if isinstance(t, sql.Identifier):
        d['wild'] = t.is_wildcard()
        d['cast'] = safe(t.get_typecast)
        d['order'] = safe(t.get_ordering)
        d['arr'] = sx(safe(t.get_array_indices) if False else safe(lambda: list(t.get_array_indices())))
    if isinstance(t, sql.IdentifierList):
        d['ids'] = sx(safe(lambda: list(t.get_identifiers())))
    if isinstance(t, sql.Function):
        d['params'] = sx(safe(lambda: list(t.get_parameters())))
        d['window'] = sx(safe(t.get_window))
    if isinstance(t, sql.Comparison):
        d['left'] = sx(safe(lambda: t.left))
        d['right'] = sx(safe(lambda: t.right))
    if isinstance(t, sql.Comment):
        d['multi'] = t.is_multiline()
    if isinstance(t, sql.Case):
        d['cases'] = sx(safe(lambda: t.get_cases()))
        d['cases_ws'] = sx(safe(lambda: t.get_cases(skip_ws=True)))
    return d


def dump(t, depth=0):
    out = []
    pad = ' ' * depth
    flags = ''
    for name in ('is_keyword', 'is_whitespace', 'is_group'):
        flags += '1' if getattr(t, name, None) else '0'
    line = f'{pad}{type(t).__name__}|{t.ttype}|{t.value!r}|{flags}'
    info = node_info(t)
    if info:
        line += '|' + repr(info)
    out.append(line)
    if isinstance(t, sql.TokenList):
        for c in t.tokens:
            assert c.parent is t
            out.extend(dump(c, depth + 1))
    return out


def parse_dump(s):
    return [dump(st) and '\n'.join(dump(st)) for st in sqlparse.parse(s)]
