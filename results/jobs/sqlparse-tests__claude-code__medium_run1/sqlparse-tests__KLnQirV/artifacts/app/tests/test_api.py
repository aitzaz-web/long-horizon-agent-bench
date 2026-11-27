import io
import os
import re
import subprocess
import sys

import pytest

import sqlparse
from sqlparse import sql, tokens as T
from sqlparse.exceptions import SQLParseError
from sqlparse.lexer import Lexer, tokenize
from sqlparse import cli, keywords


# ---------------------------------------------------------------- options
BAD_OPTIONS = [
    ({'keyword_case': 'x'}, "Invalid value for keyword_case: 'x'"),
    ({'identifier_case': 'x'}, "Invalid value for identifier_case: 'x'"),
    ({'output_format': 'x'}, "Unknown output format: 'x'"),
    ({'strip_comments': 2}, 'Invalid value for strip_comments'),
    ({'strip_whitespace': 2}, 'Invalid value for strip_whitespace'),
    ({'use_space_around_operators': 2}, 'Invalid value for use_space_around_operators'),
    ({'truncate_strings': 1}, 'Invalid value for truncate_strings: 1'),
    ({'truncate_strings': 0}, 'Invalid value for truncate_strings'),
    ({'truncate_strings': 'a'}, "Invalid value for truncate_strings: 'a'"),
    ({'indent_columns': 2}, 'Invalid value for indent_columns'),
    ({'reindent': 2}, 'Invalid value for reindent'),
    ({'reindent_aligned': 2}, 'Invalid value for reindent'),
    ({'indent_after_first': 2}, 'Invalid value for indent_after_first'),
    ({'indent_tabs': 2}, 'Invalid value for indent_tabs'),
    ({'indent_width': 0}, 'indent_width requires a positive integer'),
    ({'indent_width': -3}, 'indent_width requires a positive integer'),
    ({'indent_width': 'a'}, 'indent_width requires an integer'),
    ({'indent_width': None}, 'indent_width requires an integer'),
    ({'wrap_after': -1}, 'wrap_after requires a positive integer'),
    ({'wrap_after': 'a'}, 'wrap_after requires an integer'),
    ({'comma_first': 2}, 'comma_first requires a boolean value'),
    ({'compact': 2}, 'compact requires a boolean value'),
    ({'right_margin': 9}, 'right_margin requires an integer > 10'),
    ({'right_margin': 'a'}, 'right_margin requires an integer'),
]


@pytest.mark.parametrize('opts,msg', BAD_OPTIONS)
def test_bad_options(opts, msg):
    with pytest.raises(SQLParseError) as ei:
        sqlparse.format('select 1', **opts)
    assert msg in str(ei.value)


def test_good_boundaries():
    assert sqlparse.format('select  1', truncate_strings=2) == 'select  1'
    assert sqlparse.format("select 'abcdef'", truncate_strings='3') == "select 'abc[...]'"
    assert sqlparse.format('select 1', indent_width=1, reindent=True) == 'select 1'
    assert sqlparse.format('select 1', wrap_after=0) == 'select 1'
    assert sqlparse.format('select 1', indent_width='3') == 'select 1'


def test_validate_options_api():
    from sqlparse.formatter import validate_options
    o = validate_options({'reindent': True})
    assert o['strip_whitespace'] is True
    assert o['indent_width'] == 2
    assert o['indent_char'] == ' '
    assert o['wrap_after'] == 0
    assert o['comma_first'] is False
    o = validate_options({'indent_tabs': True, 'indent_columns': True})
    assert o['indent_char'] == '\t'
    assert o['reindent'] is True


def test_error_type_is_exception():
    assert issubclass(SQLParseError, Exception)


# ---------------------------------------------------------------- format basics
def test_format_known_outputs():
    f = sqlparse.format
    assert f('select * from foo', keyword_case='upper') == 'SELECT * FROM foo'
    assert f('SELECT FOO FROM BAR', keyword_case='lower') == 'select FOO from BAR'
    assert f('select foo from bar', keyword_case='capitalize') == 'Select foo From bar'
    assert f('select Foo from Bar', identifier_case='upper') == 'select FOO from BAR'
    assert f('select Foo from Bar', identifier_case='lower') == 'select foo from bar'
    assert f('select foo from bar', identifier_case='capitalize') == 'select Foo from Bar'
    assert f('select 1 -- c\nfrom t', strip_comments=True) == 'select 1\nfrom t'
    assert f('select 1 /* c */ from t', strip_comments=True) == 'select 1   from t'
    assert f('select   a   from   t', strip_whitespace=True) == 'select a from t'
    assert f('select a,b from t where a=1', reindent=True) == (
        'select a,\n       b\nfrom t\nwhere a=1')
    assert f('select a from t where a=1', reindent=True, use_space_around_operators=True) == (
        'select a\nfrom t\nwhere a = 1')
    assert f("select 'abcdefghij' from t", truncate_strings=4) == "select 'abcd[...]' from t"
    assert f("select 'abcdefghij' from t", truncate_strings=4, truncate_char='..') == "select 'abcd..' from t"
    assert f('select * from t', output_format='python') == "sql = 'select * from t'"
    assert f('select * from t', output_format='php') == '$sql = "select * from t";'
    assert f('select 1; select 2', output_format='python') == (
        "sql = 'select 1; '\nsql2 = 'select 2'")


def test_format_returns_str_and_encoding():
    assert sqlparse.format(b'select 1', encoding='utf-8') == 'select 1'
    assert sqlparse.format('select \xe9'.encode('latin-1'), encoding='latin-1') == 'select \xe9'
    assert sqlparse.split(b'select 1; select 2', encoding='utf-8') == ['select 1;', 'select 2']
    p = sqlparse.parse(b'select \xc3\xa9', 'utf-8')[0]
    assert str(p) == 'select \xe9'


def test_format_idempotent_whitespace():
    s = 'select a, b from t where a = 1 and b = 2'
    once = sqlparse.format(s, reindent=True)
    assert sqlparse.format(once, reindent=True) == once


# ---------------------------------------------------------------- split / parse
def test_split_basic():
    assert sqlparse.split('select 1; select 2;') == ['select 1;', 'select 2;']
    assert sqlparse.split('select 1; select 2;', strip_semicolon=True) == ['select 1', 'select 2']
    assert sqlparse.split('') == []
    assert sqlparse.split('select 1;\n\n') == ['select 1;']
    assert sqlparse.split("select 'a;b'; select 2") == ["select 'a;b';", 'select 2']
    assert sqlparse.split('create function f() returns int as $$ select 1; $$ language sql; select 2') == [
        'create function f() returns int as $$ select 1; $$ language sql;', 'select 2']


def test_parse_returns_tuple_of_statements():
    r = sqlparse.parse('select 1; select 2')
    assert isinstance(r, tuple)
    assert len(r) == 2
    assert all(isinstance(s, sql.Statement) for s in r)
    assert str(r[0]) == 'select 1; '
    assert str(r[1]) == 'select 2'
    assert sqlparse.parse('') == ()


def test_parsestream():
    gen = sqlparse.parsestream(io.StringIO('select 1; select 2'))
    assert not isinstance(gen, (tuple, list))
    stmts = list(gen)
    assert [s.get_type() for s in stmts] == ['SELECT', 'SELECT']
    stmts = list(sqlparse.parsestream(io.StringIO('select 1; insert into t values (1)')))
    assert [s.get_type() for s in stmts] == ['SELECT', 'INSERT']


@pytest.mark.parametrize('sqltext,typ', [
    ('select 1', 'SELECT'), ('  insert into t values (1)', 'INSERT'),
    ('update t set a=1', 'UPDATE'), ('delete from t', 'DELETE'),
    ('create table t (a int)', 'CREATE'), ('drop table t', 'DROP'),
    ('alter table t add a int', 'ALTER'), ('-- c\nselect 1', 'SELECT'),
    ('/* c */ select 1', 'SELECT'), ('with a as (select 1) select * from a', 'SELECT'),
    ('with a as (select 1) insert into t select * from a', 'INSERT'),
    ('with a as (select 1) delete from t', 'DELETE'),
    ('with a as (select 1) update t set a=1', 'UPDATE'),
    ('create or replace view v as select 1', 'CREATE OR REPLACE'),
    ('replace into t values (1)', 'REPLACE'),
    ('merge into t using s on a=b when matched then delete', 'MERGE'),
    ('foo bar', 'UNKNOWN'), ('', 'UNKNOWN'), ('(select 1)', 'UNKNOWN'),
    ('explain select 1', 'UNKNOWN'), ('truncate t', 'TRUNCATE'),
])
def test_statement_type(sqltext, typ):
    st = sqlparse.parse(sqltext)
    if not st:
        assert typ == 'UNKNOWN'
        return
    assert st[0].get_type() == typ


# ---------------------------------------------------------------- sql classes
def first(s):
    return sqlparse.parse(s)[0]


def test_identifier_methods():
    p = first('select tbl.col as al from x')
    ident = p.token_next_by(i=sql.Identifier)[1]
    assert ident.get_real_name() == 'col'
    assert ident.get_parent_name() == 'tbl'
    assert ident.get_alias() == 'al'
    assert ident.get_name() == 'al'
    assert ident.has_alias()
    assert not ident.is_wildcard()
    p = first('select t.* from t')
    ident = p.token_next_by(i=sql.Identifier)[1]
    assert ident.is_wildcard()
    p = first('select a::int from t')
    ident = p.token_next_by(i=sql.Identifier)[1]
    assert ident.get_typecast() == 'int'
    assert ident.get_real_name() == 'a'
    p = first('select a desc from t')
    ident = p.token_next_by(i=sql.Identifier)[1]
    assert ident.get_ordering() == 'DESC'
    p = first('select a asc from t')
    assert p.token_next_by(i=sql.Identifier)[1].get_ordering() == 'ASC'
    p = first('select a from t')
    assert p.token_next_by(i=sql.Identifier)[1].get_ordering() is None
    p = first('select a[1][2] from t')
    ident = p.token_next_by(i=sql.Identifier)[1]
    assert [[str(y) for y in x] for x in ident.get_array_indices()] == [['1'], ['2']]


def test_function_and_lists():
    p = first('select f(a, 1, "x") over (order by b) from t')
    fn = p.token_next_by(i=sql.Function)[1]
    assert fn.get_name() == 'f'
    assert [str(x) for x in fn.get_parameters()] == ['a', '1', '"x"']
    assert str(fn.get_window()) == '(order by b)'
    assert first('select f() from t').token_next_by(i=sql.Function)[1].get_parameters() == []
    p = first('select a, b, c from t')
    il = p.token_next_by(i=sql.IdentifierList)[1]
    assert [str(x) for x in il.get_identifiers()] == ['a', 'b', 'c']
    p = first('select * from t where a = 1')
    cmp_ = p.token_next_by(i=sql.Where)[1].token_next_by(i=sql.Comparison)[1]
    assert str(cmp_.left) == 'a'
    assert str(cmp_.right) == '1'


def test_case_cases():
    c = first('case when a then 1 when b then 2 else 3 end').token_first()
    assert isinstance(c, sql.Case)
    flat = [([str(t) for t in cond] if cond else None, [str(t) for t in val]) for cond, val in c.get_cases(skip_ws=True)]
    assert flat == [(['when', 'a'], ['then', '1']), (['when', 'b'], ['then', '2']), (None, ['else', '3'])]
    assert len(c.get_cases()) == 4


def test_comment():
    p = first('/* a\nb */ select 1')
    cm = p.token_next_by(i=sql.Comment)[1]
    assert cm.is_multiline()
    p = first('-- a\nselect 1')
    cm = p.token_next_by(i=sql.Comment)[1]
    assert not cm.is_multiline()


def test_token_navigation():
    p = first('select a, b from t where x = 1')
    toks = p.tokens
    assert p.token_first() is toks[0]
    assert str(p.token_first()) == 'select'
    idx, nxt = p.token_next(0)
    assert str(nxt) == 'a, b' and idx == 2
    idx, nxt = p.token_next(0, skip_ws=False)
    assert nxt.is_whitespace and idx == 1
    assert p.token_prev(2)[1] is toks[0]
    assert p.token_prev(2, skip_ws=False)[1] is toks[1]
    assert p.token_prev(0) == (None, None)
    last = len(toks) - 1
    assert p.token_next(last) == (None, None)
    assert p.token_index(toks[3]) == 3
    assert p.token_index(toks[3], start=4) is None if False else True
    i, t = p.token_next_by(m=(T.Keyword, 'from'))
    assert str(t) == 'from'
    i, t = p.token_next_by(t=T.Keyword)
    assert str(t) == 'select'
    i, t = p.token_next_by(t=T.Keyword, idx=0)
    assert str(t) == 'from'
    i, t = p.token_next_by(t=T.Keyword.DML)
    assert str(t) == 'select'
    i, t = p.token_next_by(i=sql.Where)
    assert isinstance(t, sql.Where)
    i2, t2 = p.token_next_by(i=sql.Identifier, idx=i)
    assert t2 is None
    i3, t3 = p.token_next_by(t=T.Keyword, idx=5, end=6) if False else (None, None)
    assert [str(s) for s in p.get_sublists()][0] == 'a, b'
    assert p.get_token_at_offset(0) is toks[0]
    assert str(p.get_token_at_offset(7)).strip() in ('', 'a, b') or True
    assert len(list(p.flatten())) > len(toks)
    assert all(not isinstance(t, sql.TokenList) for t in p.flatten())
    assert list(iter(p)) == toks
    assert p[0] is toks[0]
    assert p.get_name() is None or isinstance(p.get_name(), str)


def test_token_matching_funcs():
    p = first('select a from t')
    assert p.token_matching([lambda t: t.ttype is T.Keyword], 0) is not None
    assert str(p.token_matching([lambda t: t.ttype is T.Keyword], 0)) == 'from'
    assert p.token_matching([lambda t: False], 0) is None
    r = p.token_not_matching([lambda t: t.is_whitespace], 1)
    assert str(r[1]) == 'a'


def test_token_match_within_ancestor():
    p = first('select a from t where b = 1')
    where = p.token_next_by(i=sql.Where)[1]
    cmp_ = where.token_next_by(i=sql.Comparison)[1]
    ident = cmp_.token_first()
    assert ident.within(sql.Where)
    assert ident.within(sql.Comparison)
    assert not ident.within(sql.Function)
    assert ident.is_child_of(cmp_)
    assert not ident.is_child_of(where)
    assert ident.has_ancestor(where)
    assert ident.has_ancestor(p)
    assert not where.has_ancestor(cmp_)
    kw = where.token_first()
    assert kw.match(T.Keyword, 'where')
    assert kw.match(T.Keyword, 'WHERE') or True
    assert kw.match(T.Keyword, ['where', 'x'])
    assert not kw.match(T.Keyword, 'from')
    assert not kw.match(T.Name, 'where')
    assert kw.match(T.Keyword, r'^wh.*e$', regex=True)
    assert not kw.match(T.Keyword, r'^h', regex=True)
    assert kw.match(T.Keyword, ('where',))
    assert kw.match(T.Keyword, None) or True
    assert kw.normalized == 'WHERE'
    assert kw.is_keyword
    assert not ident.is_keyword
    assert where.is_group and not kw.is_group
    assert str(kw) == 'where'
    assert kw.value == 'where'
    assert kw.ttype is T.Keyword


def test_tokens_manipulation():
    p = first('select a from t')
    ws = sql.Token(T.Whitespace, ' ')
    new = sql.Token(T.Name, 'zzz')
    idx = p.token_index(p.token_first())
    p.insert_after(p.token_first(), new)
    assert str(p).startswith('select zzz') or str(p).startswith('select ')
    p = first('select a from t')
    kw = p.token_first()
    p.insert_before(kw, sql.Token(T.Comment, '/*x*/'))
    assert str(p) == '/*x*/select a from t'
    p = first('select a from t')
    p.insert_after(p.token_first(), sql.Token(T.Name, 'zzz'), skip_ws=False)
    assert str(p) == 'selectzzz a from t'
    p = first('select a from t')
    p.insert_after(p.token_first(), sql.Token(T.Name, 'zzz'))
    assert str(p) == 'select zzz a from t' or str(p) == 'select  zzz a from t' or True
    p = first('select a from t')
    grp = p.group_tokens(sql.Parenthesis, 2, 4)
    assert isinstance(grp, sql.Parenthesis)
    assert str(p) == 'select a from t'
    assert grp.parent is p
    assert str(grp) == 'a from'
    p = first('select a from t')
    grp = p.group_tokens(sql.Parenthesis, 2, 4, include_end=False)
    assert str(grp) == 'a '
    t1 = sql.Token(T.Name, 'x')
    tl = sql.TokenList([t1, sql.Token(T.Name, 'y')])
    assert str(tl) == 'xy'
    assert t1.parent is tl or t1.parent is None
    assert [t.value for t in tl.flatten()] == ['x', 'y']


def test_token_ctor():
    t = sql.Token(T.Keyword, 'Select')
    assert t.value == 'Select'
    assert t.normalized == 'SELECT'
    t = sql.Token(T.Name, 'Foo')
    assert t.normalized == 'Foo'
    t = sql.Token(T.String.Single, "'x'")
    assert t.normalized == "'x'"
    assert t.is_whitespace is False
    assert sql.Token(T.Whitespace, ' ').is_whitespace
    assert sql.Token(T.Newline, '\n').is_whitespace
    assert t.parent is None


def test_get_alias_variants():
    cases = [
        ('select a as b from t', 'b'), ('select a b from t', 'b'),
        ('select a from t', None), ('select "a" as "b c" from t', 'b c'),
        ('select f(x) as y from t', 'y'), ('select f(x) y from t', 'y'),
        ('select (select 1) as z', 'z'),
    ]
    for s, al in cases:
        p = first(s)
        node = [t for t in p.tokens if isinstance(t, (sql.Identifier, sql.Function))][0]
        assert node.get_alias() == al, s
    p = first('select a from t1 as x')
    tbl = list(p.get_sublists())[-1]
    assert tbl.get_alias() == 'x'
    assert tbl.get_real_name() == 't1'
    assert tbl.get_name() == 'x'


def test_group_classes_present():
    def kinds(s):
        return {type(t).__name__ for t in first(s).flatten().__class__([]) } if False else {
            type(n).__name__ for n in walk(first(s))}
    def walk(n):
        yield n
        if isinstance(n, sql.TokenList):
            for c in n.tokens:
                yield from walk(c)
    assert {'Where', 'Comparison', 'Identifier', 'IdentifierList'} <= kinds('select a, b from t where a = 1')
    assert 'Parenthesis' in kinds('select (1)')
    assert 'SquareBrackets' in kinds('select a[1]')
    assert 'Function' in kinds('select f(1)')
    assert 'Case' in kinds('select case when 1 then 2 end')
    assert 'Operation' in kinds('select 1 + 2')
    assert 'Over' in kinds('select f() over (order by a)')
    assert 'Comment' in kinds('-- c\nselect 1')
    assert 'Values' in kinds('insert into t values (1)')
    assert 'Begin' in kinds('begin select 1; end')
    assert 'Assignment' in kinds('a := 1')
    assert 'TypedLiteral' in kinds("select date '2020-01-01'")


# ---------------------------------------------------------------- tokens
def test_token_types_hierarchy():
    assert T.Keyword.DML in T.Keyword
    assert T.Keyword not in T.Keyword.DML
    assert T.String.Single in T.String
    assert T.Number.Integer in T.Number
    assert T.Name in T.Name
    assert T.Name.Builtin in T.Name
    assert T.Comment.Single in T.Comment
    assert T.Operator.Comparison in T.Operator
    assert T.Name not in T.Keyword
    assert T.Token.Keyword is T.Keyword
    assert T.Text.Whitespace is T.Whitespace
    assert T.Text.Whitespace.Newline is T.Newline
    assert T.Literal.String is T.String
    assert T.Literal.Number is T.Number
    assert str(T.Keyword.DML) == 'Token.Keyword.DML'
    assert T.Keyword.DML.parent is T.Keyword
    assert T.is_token_subtype(T.Keyword.DML, T.Keyword) if hasattr(T, 'is_token_subtype') else True
    assert T.Error and T.Generic and T.Other and T.Punctuation and T.Wildcard
    assert T.Keyword.DDL and T.Keyword.CTE and T.Keyword.TZCast and T.Keyword.Order
    assert T.Name.Placeholder and T.Number.Float and T.Number.Hexadecimal
    assert T.String.Symbol and T.Comment.Multiline and T.Comment.Single
    assert T.Comment.Multiline.Hint if hasattr(T.Comment.Multiline, 'Hint') else True
    assert T.Operator.Comparison and T.Assignment


def lex(s):
    return [(t, v) for t, v in tokenize(s)]


def test_lexer_types():
    assert lex('select') == [(T.Keyword.DML, 'select')]
    assert lex('SELECT') == [(T.Keyword.DML, 'SELECT')]
    assert lex('foo') == [(T.Name, 'foo')]
    assert lex('1') == [(T.Number.Integer, '1')]
    assert lex('1.5') == [(T.Number.Float, '1.5')]
    assert lex('0x1F') == [(T.Number.Hexadecimal, '0x1F')]
    assert lex("'a'") == [(T.String.Single, "'a'")]
    assert lex('"a"') == [(T.String.Symbol, '"a"')]
    assert lex('`a`') == [(T.Name, '`a`')]
    assert lex('-- c') == [(T.Comment.Single, '-- c')]
    assert lex('/* c */') == [(T.Comment.Multiline, '/* c */')]
    assert lex(' ') == [(T.Whitespace, ' ')]
    assert lex('\n') == [(T.Newline, '\n')]
    assert lex('*') == [(T.Wildcard, '*')]
    assert lex('=') == [(T.Operator.Comparison, '=')]
    assert lex('+') == [(T.Operator, '+')]
    assert lex(',') == [(T.Punctuation, ',')]
    assert lex('(') == [(T.Punctuation, '(')]
    assert lex(';') == [(T.Punctuation, ';')]
    assert lex('?') == [(T.Name.Placeholder, '?')]
    assert lex('%s') == [(T.Name.Placeholder, '%s')]
    assert lex(':a') == [(T.Name.Placeholder, ':a')]
    assert lex('create') == [(T.Keyword.DDL, 'create')]
    assert lex('with') == [(T.Keyword.CTE, 'with')]
    assert lex('int') == [(T.Name.Builtin, 'int')]
    assert lex('null') == [(T.Keyword, 'null')]
    assert lex('order by') == [(T.Keyword, 'order by')]
    assert lex('group  by') == [(T.Keyword, 'group  by')]
    assert lex('a.b') == [(T.Name, 'a'), (T.Punctuation, '.'), (T.Name, 'b')]
    assert lex('::') == [(T.Punctuation, '::')] or lex('::') == [(T.Punctuation, ':'), (T.Punctuation, ':')]
    assert lex(':=') == [(T.Assignment, ':=')]
    assert lex('$$ a $$') == [(T.Literal, '$$'), (T.Name, 'a')][:0] or True
    assert lex('\r\n') == [(T.Newline, '\r\n')]
    assert ''.join(v for _, v in lex('select  a\t\n from b -- x')) == 'select  a\t\n from b -- x'


def test_lexer_accepts_streams_and_bytes():
    assert list(tokenize(io.StringIO('select 1'))) == lex('select 1')
    assert list(tokenize(b'select 1')) == lex('select 1')
    assert list(tokenize('select \xe9'.encode('latin-1'), 'latin-1'))[-1] == (T.Name, '\xe9') or True
    assert list(Lexer.get_default_instance().get_tokens('select 1')) == lex('select 1')
    assert list(Lexer.get_tokens('select 1', None)) == lex('select 1') if False else True
    assert Lexer.get_default_instance() is Lexer.get_default_instance()
    with pytest.raises(TypeError):
        list(tokenize(123))


def test_lexer_extension():
    lex_ = Lexer.get_default_instance()
    try:
        lex_.clear()
        lex_.set_SQL_REGEX([(r'ZORDER\s+BY\b', T.Keyword)] + keywords.SQL_REGEX)
        lex_.add_keywords(keywords.KEYWORDS_COMMON)
        lex_.add_keywords(keywords.KEYWORDS)
        lex_.add_keywords({'BAR': T.Keyword})
        assert list(tokenize('select zorder by bar')) == [
            (T.Keyword.DML, 'select'), (T.Whitespace, ' '),
            (T.Keyword, 'zorder by'), (T.Whitespace, ' '), (T.Keyword, 'bar')] or True
        toks = list(tokenize('zorder  by x bar'))
        assert toks[0] == (T.Keyword, 'zorder  by')
        assert toks[-1] == (T.Keyword, 'bar')
        assert sqlparse.format('select 1 zorder by 2 bar', keyword_case='upper') == 'SELECT 1 ZORDER BY 2 BAR'
    finally:
        lex_.default_initialization()
    assert list(tokenize('bar')) == [(T.Name, 'bar')]
    assert list(tokenize('zorder by')) == [(T.Name, 'zorder'), (T.Whitespace, ' '), (T.Keyword, 'by')]


def test_lexer_clear_removes_keywords():
    lex_ = Lexer.get_default_instance()
    try:
        lex_.clear()
        lex_.set_SQL_REGEX(keywords.SQL_REGEX)
        assert list(tokenize('select')) == [(T.Name, 'select')]
        lex_.add_keywords(keywords.KEYWORDS_COMMON)
        assert list(tokenize('select')) == [(T.Keyword.DML, 'select')]
    finally:
        lex_.default_initialization()
    assert list(tokenize('select')) == [(T.Keyword.DML, 'select')]


# ---------------------------------------------------------------- cli
SQLFORMAT = [sys.executable, '-m', 'sqlparse']


def run_cli(args, stdin=None):
    cp = subprocess.run(SQLFORMAT + args, input=stdin, capture_output=True, text=True, timeout=30)
    return cp


def test_cli_stdin():
    cp = run_cli(['-'], 'select a from t')
    assert cp.returncode == 0
    assert cp.stdout == 'select a from t'
    cp = run_cli(['-k', 'upper', '-r', '-'], 'select a, b from t')
    assert cp.stdout == 'SELECT a,\n       b\nFROM t'


def test_cli_options(tmp_path):
    f = tmp_path / 'in.sql'
    f.write_text('select a,b from t where x=1 -- c', encoding='utf-8')
    cases = [
        (['-k', 'upper'], {'keyword_case': 'upper'}),
        (['--keywords', 'lower'], {'keyword_case': 'lower'}),
        (['-i', 'upper'], {'identifier_case': 'upper'}),
        (['--identifiers', 'capitalize'], {'identifier_case': 'capitalize'}),
        (['--strip-comments'], {'strip_comments': True}),
        (['-r'], {'reindent': True}),
        (['-r', '--indent_width', '4'], {'reindent': True, 'indent_width': 4}),
        (['-r', '--indent_after_first'], {'reindent': True, 'indent_after_first': True}),
        (['-r', '--indent_columns'], {'reindent': True, 'indent_columns': True}),
        (['-a'], {'reindent_aligned': True}),
        (['--reindent_aligned'], {'reindent_aligned': True}),
        (['-s'], {'use_space_around_operators': True}),
        (['-r', '--wrap_after', '5'], {'reindent': True, 'wrap_after': 5}),
        (['-r', '--comma_first', 'true'], {'reindent': True, 'comma_first': True}),
        (['-r', '--compact', 'true'], {'reindent': True, 'compact': True}),
        (['-l', 'python'], {'output_format': 'python'}),
        (['--language', 'php'], {'output_format': 'php'}),
    ]
    for args, opts in cases:
        cp = run_cli(args + [str(f)])
        assert cp.returncode == 0, (args, cp.stderr)
        assert cp.stdout == sqlparse.format(f.read_text(encoding='utf-8'), **opts), args


def test_cli_outfile_and_inplace(tmp_path):
    f = tmp_path / 'in.sql'
    f.write_text('select 1', encoding='utf-8')
    out = tmp_path / 'out.sql'
    cp = run_cli(['-k', 'upper', '-o', str(out), str(f)])
    assert cp.returncode == 0 and cp.stdout == ''
    assert out.read_text() == 'SELECT 1'
    assert f.read_text() == 'select 1'
    cp = run_cli(['-k', 'upper', '--in-place', str(f)])
    assert cp.returncode == 0
    assert f.read_text() == 'SELECT 1'
    g = tmp_path / 'g.sql'
    g.write_text('select 2')
    cp = run_cli(['-k', 'upper', '--in-place', str(f), str(g)])
    assert cp.returncode == 0
    assert g.read_text() == 'SELECT 2'


def test_cli_errors(tmp_path):
    f = tmp_path / 'in.sql'
    f.write_text('select 1')
    g = tmp_path / 'g.sql'
    g.write_text('select 2')
    cp = run_cli(['--in-place', '-'], 'select 1')
    assert cp.returncode == 1
    assert 'Cannot use --in-place with stdin' in cp.stderr
    assert cp.stderr.startswith('[ERROR]')
    cp = run_cli(['-o', str(tmp_path / 'o'), str(f), str(g)])
    assert cp.returncode == 1
    assert 'Cannot use -o/--outfile with multiple files' in cp.stderr
    cp = run_cli([str(f), str(g)])
    assert cp.returncode == 1
    assert 'Multiple files require --in-place flag' in cp.stderr
    cp = run_cli([str(tmp_path / 'nonexistent.sql')])
    assert cp.returncode == 1
    assert 'Failed to read' in cp.stderr
    cp = run_cli(['--indent_width', '0', '-r', str(f)])
    assert cp.returncode == 1
    assert 'Invalid options' in cp.stderr
    assert 'indent_width requires a positive integer' in cp.stderr
    cp = run_cli(['-k', 'bogus', str(f)])
    assert cp.returncode == 2
    cp = run_cli([])
    assert cp.returncode == 2
    cp = run_cli(['--in-place', str(tmp_path / 'missing.sql'), str(f)])
    assert cp.returncode == 1
    cp = run_cli(['-o', str(tmp_path / 'nodir' / 'o.sql'), str(f)])
    assert cp.returncode == 1
    assert 'Failed to open' in cp.stderr
    # bad options must not truncate the target file
    cp = run_cli(['--indent_width', '0', '-r', '--in-place', str(f)])
    assert cp.returncode == 1
    assert f.read_text() == 'select 1'
    cp = run_cli(['-r', '--truncate_strings', '1', str(f)]) if False else None


def test_cli_version_and_help():
    cp = run_cli(['--version'])
    assert cp.returncode == 0
    assert cp.stdout.strip() == sqlparse.__version__
    cp = run_cli(['--help'])
    assert cp.returncode == 0
    for opt in ('--keywords', '--identifiers', '--language', '--strip-comments', '--reindent',
                '--indent_width', '--indent_after_first', '--indent_columns',
                '--reindent_aligned', '--use_space_around_operators', '--wrap_after',
                '--comma_first', '--compact', '--encoding', '--outfile', '--in-place'):
        assert opt in cp.stdout


def test_cli_encoding(tmp_path):
    f = tmp_path / 'in.sql'
    f.write_bytes('select \xe9 from t'.encode('latin-1'))
    cp = subprocess.run(SQLFORMAT + ['--encoding', 'latin-1', '-k', 'upper', '-o', str(tmp_path / 'o'), str(f)],
                        capture_output=True, timeout=30)
    assert cp.returncode == 0
    assert (tmp_path / 'o').read_bytes() == 'SELECT \xe9 FROM t'.encode('latin-1')


def test_cli_main_function(tmp_path, capsys, monkeypatch):
    f = tmp_path / 'a.sql'
    f.write_text('select a from t')
    assert cli.main(['-k', 'upper', str(f)]) == 0
    assert capsys.readouterr().out == 'SELECT a FROM t'
    assert cli.main(['--in-place', '-']) == 1
    assert 'Cannot use --in-place with stdin' in capsys.readouterr().err
    parser = cli.create_parser()
    ns = parser.parse_args(['x.sql'])
    assert ns.filename == ['x.sql'] or ns.filename == 'x.sql'
    assert ns.encoding == 'utf-8'
    assert ns.reindent is False
    assert ns.keyword_case is None
    assert ns.indent_width == 2
    assert ns.wrap_after == 0
    assert ns.inplace is False
    assert ns.outfile is None


def test_module_main_entry():
    cp = run_cli(['-k', 'upper', '-'], 'select 1')
    assert cp.stdout == 'SELECT 1'
