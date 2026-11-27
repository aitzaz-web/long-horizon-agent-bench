"""Milestone 3: SP004 (comma join), SP005 (keyword case), ordering."""

import pytest

import sqlparse

JOIN_MSG = 'Implicit comma join; use an explicit JOIN'


def found(sql, code):
    return [(d.line, d.column, d.statement)
            for d in sqlparse.lint(sql) if d.code == code]


def found_msg(sql, code):
    return [(d.line, d.column, d.message)
            for d in sqlparse.lint(sql) if d.code == code]


# ---- SP004 ---------------------------------------------------------------

@pytest.mark.parametrize('sql, expected', [
    ('SELECT a FROM x, y', [(1, 16, 0)]),
    ('SELECT a FROM x, y, z', [(1, 16, 0)]),
    ('select a from x, y', [(1, 16, 0)]),
    ('SELECT a FROM x JOIN y ON x.id = y.id, z', [(1, 38, 0)]),
    ('SELECT a FROM (SELECT b FROM p, q) AS s', [(1, 31, 0)]),
    ('SELECT a FROM (SELECT b FROM p, q) AS s, t',
     [(1, 31, 0), (1, 40, 0)]),
    ('SELECT a FROM x UNION SELECT b FROM y, z', [(1, 38, 0)]),
    ('DELETE FROM a, b WHERE a.id = b.id', [(1, 14, 0)]),
    ('SELECT 1; SELECT a FROM x, y', [(1, 26, 1)]),
])
def test_comma_join_reported(sql, expected):
    r"""Spec: A FROM clause starts at a `FROM` keyword.
    Spec: If a FROM clause contains one or more commas at its own depth, report **one** diagnostic for that clause, at its first such comma.
    Spec: Each FROM clause, including those in subqueries, is checked independently.
    Spec: Message: `Implicit comma join; use an explicit JOIN`
    """
    assert found(sql, 'SP004') == expected
    assert all(d.message == JOIN_MSG
               for d in sqlparse.lint(sql) if d.code == 'SP004')


@pytest.mark.parametrize('sql', [
    'SELECT a, b FROM x',
    'SELECT a FROM x JOIN y ON x.id = y.id',
    'SELECT a FROM x WHERE b IN (1, 2)',
    'SELECT a FROM x ORDER BY a, b',
    'SELECT a FROM x GROUP BY a, b',
    'SELECT a FROM x GROUP BY a HAVING COUNT(*) > 1 ORDER BY a, b',
    'SELECT a FROM generate_series(1, 3) AS g',
    'SELECT EXTRACT(YEAR FROM d), x FROM t',
    'SELECT a IS DISTINCT FROM b, c FROM t',
    'SELECT a FROM t LIMIT 10, 20',
    'SELECT a FROM t WINDOW w AS (PARTITION BY b), w2 AS (ORDER BY c)',
    'SELECT a FROM x EXCEPT SELECT b, c FROM y',
    'DELETE FROM t RETURNING a, b',
])
def test_comma_join_not_reported(sql):
    r"""Spec: Commas inside parentheses, such as function arguments or subqueries, do not count for the outer clause.
    Spec: the `)` that closes the enclosing parentheses,
    Spec: one of these keywords at the same depth: `WHERE`, `GROUP BY`, `HAVING`, `ORDER BY`, `LIMIT`, `OFFSET`, `UNION` (including `UNION ALL`), `INTERSECT`, `EXCEPT`, `RETURNING`, `WINDOW`, or another `FROM` that starts a FROM clause.
    Spec: A `FROM` whose previous significant token is the keyword `DISTINCT` (as in `IS DISTINCT FROM`) does not start a FROM clause.
    """
    assert found(sql, 'SP004') == []


# ---- SP005 ---------------------------------------------------------------

@pytest.mark.parametrize('sql', [
    'SELECT a FROM t WHERE b = 1',
    'select a from t where b = 1',
    'SELECT 1; select 2',
    "SELECT 'from' FROM t -- select\n",
    'SELECT a FROM t /* from */',
])
def test_consistent_case_not_reported(sql):
    r"""Spec: The first keyword of the statement sets the expected case:
    Spec: If it is uppercase or lowercase, that is the expected case.
    Spec: Each statement is checked independently.
    Spec: A *keyword* is a token whose `ttype` is in `sqlparse.tokens.Keyword`
    """
    assert found(sql, 'SP005') == []


@pytest.mark.parametrize('sql, expected', [
    ('SELECT a from t', [(1, 10, "Keyword 'from' should be uppercase")]),
    ('select a FROM t', [(1, 10, "Keyword 'FROM' should be lowercase")]),
    ('Select a FROM t where b = 1', [
        (1, 1, "Keyword 'Select' should be uppercase"),
        (1, 17, "Keyword 'where' should be uppercase"),
    ]),
    ('SELECT a FROM t ORDER by a',
     [(1, 17, "Keyword 'ORDER by' should be uppercase")]),
    ('SELECT a FROM (select b FROM t) s',
     [(1, 16, "Keyword 'select' should be uppercase")]),
    ('SELECT a FROM t WHERE b IS null',
     [(1, 28, "Keyword 'null' should be uppercase")]),
    ('select a from t;\nSELECT b from u', [
        (2, 10, "Keyword 'from' should be uppercase"),
    ]),
])
def test_inconsistent_case_reported(sql, expected):
    r"""Spec: Report every keyword in the statement whose case is not the expected case.
    Spec: If it is mixed, the expected case is uppercase, and the first keyword is itself reported.
    Spec: Message: `Keyword '<value>' should be uppercase` or `Keyword '<value>' should be lowercase`, where `<value>` is the keyword token exactly as written in the input.
    Spec: Mixed-case keywords never match.
    Spec: look at all keyword tokens at any depth, in order.
    Spec: the lexer may produce multi-word keywords as one token
    """
    assert found_msg(sql, 'SP005') == expected


def test_statement_index_for_case_rule():
    r"""Spec: Each statement is checked independently.
    Spec: `statement` is the 0-based index among the non-empty statements.
    """
    assert found('select a from t;\nSELECT b from u', 'SP005') == [(2, 10, 1)]


# ---- ordering across rules ----------------------------------------------

def test_diagnostics_sorted_by_line_column_code():
    r"""Spec: Diagnostics are sorted by `(line, column, code)`.
    """
    sql = 'select * FROM a, b where c = NULL'
    got = [(d.line, d.column, d.code) for d in sqlparse.lint(sql)]
    assert got == [
        (1, 8, 'SP001'),
        (1, 10, 'SP005'),
        (1, 16, 'SP004'),
        (1, 28, 'SP003'),
        (1, 30, 'SP005'),
    ]


def test_same_position_sorted_by_code():
    r"""Spec: Diagnostics are sorted by `(line, column, code)`.
    """
    got = [(d.line, d.column, d.code) for d in sqlparse.lint('Delete FROM t')]
    assert got == [(1, 1, 'SP002'), (1, 1, 'SP005')]


def test_multiline_ordering():
    r"""Spec: Diagnostics are sorted by `(line, column, code)`.
    """
    sql = 'SELECT *\nFROM a, b\nWHERE c = NULL'
    got = [(d.line, d.column, d.code) for d in sqlparse.lint(sql)]
    assert got == [(1, 8, 'SP001'), (2, 7, 'SP004'), (3, 9, 'SP003')]
