"""Milestone 1: lint() API, positions, statement indexes, SP001."""

import importlib
import pkgutil

import pytest

import sqlparse

MSG = 'Avoid SELECT *; list the columns explicitly'


def found(sql, code='SP001'):
    return [(d.line, d.column, d.statement)
            for d in sqlparse.lint(sql) if d.code == code]


def test_lint_is_a_function_returning_a_list():
    r"""Spec: It returns a new `list` of diagnostic objects (empty if nothing is found).
    """
    assert callable(sqlparse.lint)
    result = sqlparse.lint('')
    assert isinstance(result, list)
    assert result == []


def test_lint_stays_a_function_after_importing_every_submodule():
    r"""Spec: `sqlparse.lint` must be a function.
    Spec: importing it replaces the `sqlparse.lint` attribute with the module.
    """
    for mod in pkgutil.walk_packages(sqlparse.__path__, 'sqlparse.'):
        if mod.name.endswith('__main__'):
            continue
        importlib.import_module(mod.name)
    assert callable(sqlparse.lint)
    assert not isinstance(sqlparse.lint, type(pkgutil))  # not a module
    assert found('SELECT * FROM t') == [(1, 8, 0)]


def test_returns_new_list_each_call():
    r"""Spec: It returns a new `list` of diagnostic objects
    """
    a = sqlparse.lint('SELECT * FROM t')
    b = sqlparse.lint('SELECT * FROM t')
    assert a is not b


def test_diagnostic_attributes():
    r"""Spec: `code`: the rule code, a `str` such as `"SP001"`.
    Spec: `message`: the exact message text given for each rule below.
    Spec: `line`: the 1-based line number in `sql` where the diagnostic is reported.
    Spec: `column`: the 1-based column number on that line.
    Spec: `statement`: the 0-based index of the statement it belongs to
    Spec: Message: `Avoid SELECT *; list the columns explicitly`
    """
    [d] = [d for d in sqlparse.lint('SELECT * FROM t') if d.code == 'SP001']
    assert d.code == 'SP001'
    assert d.message == MSG
    assert (d.line, d.column, d.statement) == (1, 8, 0)
    assert isinstance(d.line, int) and isinstance(d.column, int)
    assert isinstance(d.statement, int)


def test_str_format():
    r"""Spec: `str(diagnostic)` returns `"{line}:{column}: {code} {message}"`
    """
    [d] = [d for d in sqlparse.lint('SELECT * FROM t') if d.code == 'SP001']
    assert str(d) == '1:8: SP001 ' + MSG


@pytest.mark.parametrize('sql, expected', [
    ('SELECT * FROM t', [(1, 8, 0)]),
    ('select * from t', [(1, 8, 0)]),
    ('SELECT a, * FROM t', [(1, 11, 0)]),
    ('SELECT t.* FROM t', [(1, 10, 0)]),
    ('SELECT DISTINCT * FROM t', [(1, 17, 0)]),
    ('SELECT ALL * FROM t', [(1, 12, 0)]),
    ('SELECT SUM(a * b), * FROM t', [(1, 20, 0)]),
    ('SELECT a FROM (SELECT * FROM t) AS s', [(1, 23, 0)]),
    ('SELECT a FROM t WHERE b IN (SELECT * FROM u)', [(1, 36, 0)]),
    ('INSERT INTO t SELECT * FROM u', [(1, 22, 0)]),
    ('SELECT * FROM a UNION ALL SELECT b.* FROM b',
     [(1, 8, 0), (1, 36, 0)]),
])
def test_select_star_reported(sql, expected):
    r"""Spec: Report every `*` token that is a select-list wildcard.
    Spec: The significant token immediately before the `*` is that `SELECT`, the keyword `DISTINCT` or `ALL`, a comma `,`, or a period `.` (as in `t.*`).
    Spec: So `SELECT *`, `SELECT a, *`, `SELECT t.*`, `SELECT DISTINCT *`, and the `*` in a subquery `(SELECT * FROM t)` are all reported.
    Spec: Keyword names in this spec, such as `FROM` or `GROUP BY`, match case-insensitively
    Spec: The diagnostic is reported at the `*`.
    """
    assert found(sql) == expected


@pytest.mark.parametrize('sql', [
    'SELECT COUNT(*) FROM t',
    'SELECT a * b FROM t',
    'SELECT 2*3',
    'SELECT a, b * c FROM t',
    'SELECT a, b FROM t ORDER BY a * 2',
    "SELECT '*' FROM t",
    'SELECT a /* * */ FROM t',
    'SELECT a FROM t -- select *\n',
    'DELETE FROM t RETURNING *',
])
def test_select_star_not_reported(sql):
    r"""Spec: `COUNT(*)` is not, because its `*` is at a deeper depth, and neither is the multiplication in `SELECT a * b`.
    Spec: There is a preceding `SELECT` keyword at the same depth in the same enclosing parentheses
    Spec: Parentheses inside string literals or comments are not punctuation tokens and do not count.
    Spec: The *significant* tokens are all tokens except whitespace and comments.
    """
    assert found(sql) == []


def test_positions_are_multiline_and_relative_to_whole_input():
    r"""Spec: `line` and `column` describe where the reported token *starts* in the original `sql` string.
    Spec: Positions refer to the whole input, not to the individual statement.
    Spec: a tab or any other single character counts as one column.
    """
    sql = 'SELECT a\nFROM t;\n\nSELECT\n\t*\nFROM u'
    assert found(sql) == [(5, 2, 1)]


def test_statement_index_skips_empty_statements():
    r"""Spec: A statement is *empty* if every token in it is whitespace, a comment, or a `;`.
    Spec: Empty statements are skipped when counting, so `statement` is the 0-based index among the non-empty statements.
    """
    assert found('SELECT 1;;\n-- note\nSELECT *') == [(3, 8, 1)]


def test_statement_indexes_for_several_statements():
    r"""Spec: Statements are what `sqlparse.parse(sql)` returns.
    Spec: `statement` is the 0-based index among the non-empty statements.
    """
    sql = 'SELECT * FROM a; SELECT * FROM b; SELECT * FROM c'
    assert found(sql) == [(1, 8, 0), (1, 25, 1), (1, 42, 2)]


def test_only_comments_gives_no_diagnostics():
    r"""Spec: It returns a new `list` of diagnostic objects (empty if nothing is found).
    """
    assert sqlparse.lint('-- just a comment\n') == []
    assert sqlparse.lint('   \n\n') == []


def test_carriage_return_is_an_ordinary_character():
    r"""Spec: Lines are separated by `"\n"` only.
    Spec: a tab or any other single character counts as one column.
    """
    assert found('SELECT 1;\r\nSELECT *') == [(2, 8, 1)]
    assert found('SELECT a,\r * FROM t') == [(1, 12, 0)]


def test_columns_count_characters_not_bytes():
    r"""Spec: Columns count characters (Python `str` positions)
    """
    assert found("SELECT 'é', * FROM t") == [(1, 13, 0)]
