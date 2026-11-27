"""Sanity solution (not an expert reference): a small public-API suite."""

import pytest

import sqlparse
from sqlparse import sql, tokens as T
from sqlparse.exceptions import SQLParseError


def test_split_two_statements():
    assert sqlparse.split('select 1; select 2;') == ['select 1;', 'select 2;']


def test_split_strip_semicolon():
    assert sqlparse.split('select 1; select 2', strip_semicolon=True) == ['select 1', 'select 2']


def test_split_keeps_semicolon_in_string():
    assert sqlparse.split("select 'a;b'; select 2") == ["select 'a;b';", 'select 2']


def test_parse_roundtrip():
    s = 'SELECT a, b FROM t WHERE c = 1 -- comment\n'
    assert str(sqlparse.parse(s)[0]) == s


@pytest.mark.parametrize('s, kind', [
    ('select * from t', 'SELECT'), ('INSERT INTO t VALUES (1)', 'INSERT'),
    ('update t set a = 1', 'UPDATE'), ('delete from t', 'DELETE'),
    ('create table t (a int)', 'CREATE'), ('  -- c\n select 1', 'SELECT'),
    ('foo bar', 'UNKNOWN'),
])
def test_statement_type(s, kind):
    assert sqlparse.parse(s)[0].get_type() == kind


def test_identifier_alias_and_names():
    stmt = sqlparse.parse('select a.b as c from t')[0]
    ident = next(t for t in stmt.tokens if isinstance(t, sql.Identifier))
    assert ident.get_alias() == 'c'
    assert ident.get_real_name() == 'b'
    assert ident.get_parent_name() == 'a'
    assert ident.get_name() == 'c'


def test_identifier_list():
    stmt = sqlparse.parse('select a, b, c from t')[0]
    il = next(t for t in stmt.tokens if isinstance(t, sql.IdentifierList))
    assert [str(i) for i in il.get_identifiers()] == ['a', 'b', 'c']


def test_where_clause_grouped():
    stmt = sqlparse.parse('select a from t where b = 1')[0]
    assert isinstance(stmt.tokens[-1], sql.Where)


def test_function_parameters():
    stmt = sqlparse.parse('select max(a, b) from t')[0]
    fn = next(t for t in stmt.flatten() if t.ttype is T.Name and t.value == 'max').parent
    while not isinstance(fn, sql.Function):
        fn = fn.parent
    assert [str(p) for p in fn.get_parameters()] == ['a', 'b']


def test_keyword_case_upper():
    assert sqlparse.format('select a from t', keyword_case='upper') == 'SELECT a FROM t'


def test_identifier_case_lower():
    assert sqlparse.format('select A from T', identifier_case='lower') == 'select a from t'


def test_strip_comments():
    assert sqlparse.format('select a -- c\nfrom t', strip_comments=True).strip() == 'select a\nfrom t'


def test_reindent():
    assert sqlparse.format('select a, b from t where c = 1', reindent=True) == \
        'select a,\n       b\nfrom t\nwhere c = 1'


def test_invalid_option():
    with pytest.raises(SQLParseError):
        sqlparse.format('select 1', keyword_case='sideways')


def test_token_types():
    tokens = [(t.ttype, t.value) for t in sqlparse.parse('select 1.5')[0].flatten()]
    assert (T.Keyword.DML, 'select') in tokens
    assert (T.Number.Float, '1.5') in tokens
