"""Milestone 2: SP002 (UPDATE/DELETE without WHERE), SP003 (= NULL)."""

import pytest

import sqlparse

NULL_MSG = 'Comparison with NULL is never true; use IS NULL or IS NOT NULL'


def found(sql, code):
    return [(d.line, d.column, d.statement)
            for d in sqlparse.lint(sql) if d.code == code]


def messages(sql, code):
    return [d.message for d in sqlparse.lint(sql) if d.code == code]


# ---- SP002 ---------------------------------------------------------------

@pytest.mark.parametrize('sql, expected, keyword', [
    ('DELETE FROM t', [(1, 1, 0)], 'DELETE'),
    ('delete from t', [(1, 1, 0)], 'DELETE'),
    ('UPDATE t SET a = 1', [(1, 1, 0)], 'UPDATE'),
    ('Update t SET a = 1', [(1, 1, 0)], 'UPDATE'),
    ('UPDATE t SET a = (SELECT b FROM u WHERE u.id = t.id)',
     [(1, 1, 0)], 'UPDATE'),
    ('  -- cleanup\nDELETE FROM t', [(2, 1, 0)], 'DELETE'),
    ('DELETE FROM a WHERE x = 1; DELETE FROM b', [(1, 28, 1)], 'DELETE'),
])
def test_missing_where_reported(sql, expected, keyword):
    r"""Spec: Report a statement whose first significant token is the keyword `UPDATE` or `DELETE` when the statement has no `WHERE` keyword at depth 0.
    Spec: A `WHERE` inside parentheses, such as in a subquery, does not count.
    Spec: The diagnostic is reported at the `UPDATE` or `DELETE` token.
    Spec: Message: `UPDATE without WHERE clause affects every row` or `DELETE without WHERE clause affects every row`.
    Spec: Use the keyword in upper case, whatever case the input used.
    """
    assert found(sql, 'SP002') == expected
    assert messages(sql, 'SP002') == [
        f'{keyword} without WHERE clause affects every row'] * len(expected)


@pytest.mark.parametrize('sql', [
    'UPDATE t SET a = 1 WHERE id = 2',
    'delete from t where id = 2',
    'DELETE FROM t WHERE id IN (SELECT id FROM u)',
    'SELECT * FROM t',
    'INSERT INTO t VALUES (1)',
    'WITH x AS (SELECT 1) DELETE FROM t',
])
def test_missing_where_not_reported(sql):
    r"""Spec: Report a statement whose first significant token is the keyword `UPDATE` or `DELETE` when the statement has no `WHERE` keyword at depth 0.
    Spec: A statement starting with anything else, such as `WITH`, is never reported by this rule.
    """
    assert found(sql, 'SP002') == []


# ---- SP003 ---------------------------------------------------------------

@pytest.mark.parametrize('sql, expected', [
    ('SELECT a FROM t WHERE b = NULL', [(1, 25, 0)]),
    ('SELECT a FROM t WHERE b <> NULL', [(1, 25, 0)]),
    ('SELECT a FROM t WHERE b != NULL', [(1, 25, 0)]),
    ('SELECT a FROM t WHERE NULL = b', [(1, 28, 0)]),
    ('select a from t where b = null', [(1, 25, 0)]),
    ('SELECT a FROM t WHERE b = NULL AND c = NULL',
     [(1, 25, 0), (1, 38, 0)]),
    ('SELECT * FROM t WHERE a = /* c */ NULL', [(1, 25, 0)]),
    ('SELECT CASE WHEN a = NULL THEN 1 END FROM t', [(1, 20, 0)]),
    ('UPDATE t SET a = NULL WHERE b = NULL', [(1, 31, 0)]),
    ('UPDATE t SET a = (SELECT x FROM u WHERE y = NULL) WHERE id = 1',
     [(1, 43, 0)]),
    ('UPDATE t SET a = NULL FROM u WHERE u.b = NULL', [(1, 40, 0)]),
])
def test_null_comparison_reported(sql, expected):
    r"""Spec: Report each comparison operator `=`, `<>`, or `!=` where the significant token right before it or right after it is the keyword `NULL`.
    Spec: The diagnostic is reported at the operator.
    Spec: Message: `Comparison with NULL is never true; use IS NULL or IS NOT NULL`
    Spec: So in `UPDATE t SET a = NULL WHERE b = NULL` only the second `=` is reported.
    Spec: The SET clause starts at the `SET` keyword at depth 0 and ends at the next `WHERE`, `FROM`, or `RETURNING` keyword at depth 0
    Spec: The *significant* tokens are all tokens except whitespace and comments.
    """
    assert found(sql, 'SP003') == expected
    assert messages(sql, 'SP003') == [NULL_MSG] * len(expected)


@pytest.mark.parametrize('sql', [
    'SELECT a FROM t WHERE b IS NULL',
    'SELECT a FROM t WHERE b IS NOT NULL',
    "SELECT a FROM t WHERE b = 'NULL'",
    'SELECT a FROM t WHERE b = 1',
    'UPDATE t SET a = NULL WHERE id = 1',
    'UPDATE t SET a = NULL, b = NULL WHERE c = 1',
])
def test_null_comparison_not_reported(sql):
    r"""Spec: `IS NULL`, `IS NOT NULL`, and the string `'NULL'` are not reported.
    Spec: an `=` at depth 0 inside the SET clause is an assignment and is not reported.
    """
    assert found(sql, 'SP003') == []
