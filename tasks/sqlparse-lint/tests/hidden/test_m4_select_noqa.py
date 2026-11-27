"""Milestone 4: select / ignore parameters and noqa comments."""

import pytest

import sqlparse

SQL = 'select * from a, b'   # SP001 (1,8), SP004 (1,16)


def codes(sql, **kw):
    return [d.code for d in sqlparse.lint(sql, **kw)]


# ---- select / ignore -------------------------------------------------------

def test_select_limits_rules():
    r"""Spec: If `select` is given, only those rules run
    """
    assert codes(SQL, select=['SP001']) == ['SP001']
    assert codes(SQL, select=['SP004']) == ['SP004']


def test_empty_select_runs_nothing():
    r"""Spec: an empty `select` runs no rules.
    """
    assert sqlparse.lint(SQL, select=[]) == []


def test_ignore_removes_rules():
    r"""Spec: Then any rules in `ignore` are removed.
    """
    assert codes(SQL, ignore=['SP001']) == ['SP004']
    assert codes(SQL, ignore=['SP001', 'SP004']) == []


def test_select_then_ignore():
    r"""Spec: If `select` is given, only those rules run
    Spec: Then any rules in `ignore` are removed.
    """
    assert codes(SQL, select=['SP001', 'SP004'], ignore=['SP004']) == ['SP001']


def test_select_accepts_any_iterable():
    r"""Spec: These are optional iterables of rule codes.
    """
    assert codes(SQL, select=('SP001',)) == ['SP001']
    assert codes(SQL, select={'SP004'}) == ['SP004']
    assert codes(SQL, select=(c for c in ['SP001'])) == ['SP001']


def test_none_means_all_rules():
    r"""Spec: sqlparse.lint(sql, select=None, ignore=None) -> list
    Spec: These are optional iterables of rule codes.
    """
    assert codes(SQL, select=None, ignore=None) == ['SP001', 'SP004']


@pytest.mark.parametrize('kwargs, bad', [
    ({'select': ['SP999']}, 'SP999'),
    ({'ignore': ['XX1']}, 'XX1'),
    ({'select': ['SP001', 'BOGUS']}, 'BOGUS'),
    ({'select': ['sp001']}, 'sp001'),
])
def test_unknown_code_raises_value_error(kwargs, bad):
    r"""Spec: If any code in `select` or `ignore` is not one of the five rule codes, raise `ValueError` with a message containing the unknown code.
    Spec: Codes are matched exactly, for example `"SP001"`.
    """
    with pytest.raises(ValueError) as exc:
        sqlparse.lint(SQL, **kwargs)
    assert bad in str(exc.value)


# ---- noqa ------------------------------------------------------------------

@pytest.mark.parametrize('comment', [
    '-- noqa', '-- NOQA', '--noqa', '--   noqa   ', '-- NoQa',
])
def test_bare_noqa_suppresses_everything_on_line(comment):
    r"""Spec: A single-line comment starting with `--` suppresses diagnostics reported on the line where that comment starts.
    Spec: with surrounding whitespace (including the newline) stripped
    Spec: If `body.lower() == "noqa"`, all diagnostics on that line are suppressed.
    """
    assert sqlparse.lint(f'{SQL} {comment}\n') == []
    assert sqlparse.lint(f'{SQL} {comment}') == []


def test_noqa_with_codes_suppresses_only_those():
    r"""Spec: If `body.lower()` starts with `"noqa:"`, the rest of `body` is a comma-separated list of codes
    Spec: Only diagnostics with those codes are suppressed on that line.
    """
    assert codes(f'{SQL} -- noqa: SP001') == ['SP004']
    assert codes(f'{SQL} -- noqa: SP004') == ['SP001']
    assert codes(f'{SQL} -- noqa: SP001,SP004') == []


def test_noqa_codes_case_and_whitespace_insensitive():
    r"""Spec: (whitespace around each code is allowed, and codes are compared in upper case)
    """
    assert codes(f'{SQL} -- NOQA:  sp001 , sp004 ') == []
    assert codes(f'{SQL} -- noqa:sp004') == ['SP001']


def test_noqa_only_affects_its_own_line():
    r"""Spec: suppresses diagnostics reported on the line where that comment starts.
    """
    sql = 'SELECT *\nFROM a, b -- noqa\n'
    assert [(d.line, d.code) for d in sqlparse.lint(sql)] == [(1, 'SP001')]


def test_noqa_after_semicolon_on_same_line():
    r"""Spec: suppresses diagnostics reported on the line where that comment starts.
    """
    assert sqlparse.lint('SELECT * FROM t; -- noqa\n') == []


def test_noqa_on_other_line_does_not_apply():
    r"""Spec: suppresses diagnostics reported on the line where that comment starts.
    """
    sql = '-- noqa\nSELECT * FROM t'
    assert codes(sql) == ['SP001']


@pytest.mark.parametrize('sql', [
    "SELECT *, '-- noqa' FROM t",
    'SELECT * FROM t /* noqa */',
    'SELECT * FROM t -- noqa because legacy',
    'SELECT * FROM t -- not noqa',
    'SELECT * FROM t -- noqa: SP004',
])
def test_noqa_lookalikes_do_not_suppress(sql):
    r"""Spec: Any other comment has no effect.
    Spec: Neither do `/* ... */` comments or text inside string literals that only looks like a comment.
    Spec: Only diagnostics with those codes are suppressed on that line.
    """
    assert codes(sql) == ['SP001']


def test_noqa_applies_after_select():
    r"""Spec: `noqa` handling applies after `select` and `ignore`.
    """
    assert codes(f'{SQL} -- noqa: SP004', select=['SP001']) == ['SP001']
    assert codes(f'{SQL} -- noqa: SP001', select=['SP001']) == []


def test_noqa_multiline_statement():
    r"""Spec: suppresses diagnostics reported on the line where that comment starts.
    Spec: Only diagnostics with those codes are suppressed on that line.
    """
    sql = 'DELETE FROM t -- noqa: SP002\n'
    assert codes(sql) == []
    sql = 'DELETE -- noqa: SP001\nFROM t\n'
    assert codes(sql) == ['SP002']
