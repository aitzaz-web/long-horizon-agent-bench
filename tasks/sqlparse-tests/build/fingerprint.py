"""Behavioural fingerprint of whatever `sqlparse` is importable (public API only).

  python fingerprint.py CORPUS.json OUT.json

For every SQL string in the corpus: the token tree (class names, token types,
values), str() round trip, split(), parsestream(), the public methods of every
token/group, and format() under many option combinations. Exceptions are
recorded as their type and message, so they are part of the fingerprint.
Used on the host side of the task build to check the rewrite is equivalent and
to find which mutants change observable behaviour.
"""

import io
import json
import sys

import sqlparse
from sqlparse import sql, tokens as T

FORMATS = [
    {}, {'reindent': True}, {'reindent': True, 'indent_width': 2},
    {'reindent_aligned': True}, {'keyword_case': 'upper'}, {'keyword_case': 'lower'},
    {'keyword_case': 'capitalize'}, {'identifier_case': 'upper'},
    {'identifier_case': 'lower'}, {'strip_comments': True}, {'strip_whitespace': True},
    {'use_space_around_operators': True}, {'reindent': True, 'comma_first': True},
    {'reindent': True, 'wrap_after': 20}, {'truncate_strings': 5, 'truncate_char': '[...]'},
    {'output_format': 'python'}, {'output_format': 'php'},
    {'reindent': True, 'keyword_case': 'upper', 'strip_comments': True,
     'use_space_around_operators': True},
    {'reindent': True, 'indent_tabs': True, 'indent_after_first': True},
    {'reindent': True, 'compact': True},
]


def safe(fn):
    try:
        v = fn()
        if isinstance(v, (list, tuple)):
            return [safe(lambda x=x: x) for x in v]
        if isinstance(v, sql.Token):
            return ['TOK', type(v).__name__, str(v.ttype), str(v)]
        if v is None or isinstance(v, (str, int, float, bool)):
            return v
        if hasattr(v, '__iter__') and not isinstance(v, (str, bytes)):
            return [safe(lambda x=x: x) for x in v]
        return repr(v)
    except Exception as e:  # noqa: BLE001
        return ['EXC', type(e).__name__, str(e)[:200]]


def group_info(tok):
    d = {'cls': type(tok).__name__, 'ttype': str(tok.ttype), 'value': tok.value,
         'normalized': tok.normalized, 'is_keyword': tok.is_keyword,
         'is_group': tok.is_group, 'is_whitespace': tok.is_whitespace,
         'repr': safe(lambda: repr(tok).split(' at 0x')[0])}
    if tok.is_group:
        d['children'] = [group_info(t) for t in tok.tokens]
        for m in ('get_type', 'get_name', 'get_real_name', 'get_alias', 'get_parent_name',
                  'has_alias', 'is_wildcard', 'get_typecast', 'get_ordering', 'get_array_indices',
                  'get_identifiers', 'get_parameters', 'get_cases', 'get_window'):
            if hasattr(tok, m):
                d[m] = safe(lambda m=m: getattr(tok, m)())
        for p in ('left', 'right'):
            if isinstance(tok, sql.Comparison):
                d[p] = safe(lambda p=p: getattr(tok, p))
        d['token_first'] = safe(lambda: tok.token_first())
        d['token_first_ws'] = safe(lambda: tok.token_first(skip_ws=False, skip_cm=True))
        d['flatten'] = [[str(t.ttype), t.value] for t in tok.flatten()]
        d['next0'] = safe(lambda: tok.token_next(0))
        d['prev_last'] = safe(lambda: tok.token_prev(len(tok.tokens) - 1))
        d['match_kw'] = safe(lambda: [t.match(T.Keyword, ('SELECT', 'FROM', 'WHERE'))
                                      for t in tok.tokens])
        d['within'] = safe(lambda: [t.within(sql.Parenthesis) for t in tok.flatten()][:50])
    return d


def fingerprint(s):
    out = {}
    out['split'] = safe(lambda: sqlparse.split(s))
    out['split_strip'] = safe(lambda: sqlparse.split(s, strip_semicolon=True))
    out['parse'] = safe(lambda: [group_info(st) for st in sqlparse.parse(s)])
    out['roundtrip'] = safe(lambda: [str(st) for st in sqlparse.parse(s)])
    out['stmt_type'] = safe(lambda: [st.get_type() for st in sqlparse.parse(s)])
    out['stream'] = safe(lambda: [str(st) for st in sqlparse.parsestream(io.StringIO(s))])
    out['lex'] = safe(lambda: [[str(tt), v] for tt, v in
                               sqlparse.lexer.Lexer.get_default_instance().get_tokens(s)])
    for i, opts in enumerate(FORMATS):
        out[f'fmt{i}'] = safe(lambda opts=opts: sqlparse.format(s, **opts))
    return out


def main():
    corpus = json.loads(open(sys.argv[1]).read())
    res = [fingerprint(s) for s in corpus]
    with open(sys.argv[2], 'w') as f:
        json.dump(res, f, sort_keys=True)


if __name__ == '__main__':
    main()
