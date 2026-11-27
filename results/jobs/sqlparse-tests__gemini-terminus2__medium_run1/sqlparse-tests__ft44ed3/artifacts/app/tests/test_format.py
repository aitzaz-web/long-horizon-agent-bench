import pytest

import sqlparse
from sqlparse.exceptions import SQLParseError


@pytest.mark.parametrize(
    'bad_kwargs',
    [
        {'keyword_case': 'title'},
        {'keyword_case': 123},
        {'identifier_case': 'camel'},
        {'output_format': 'ruby'},
        {'output_format': 'java'},
        {'strip_comments': 'yes'},
        {'strip_comments': None},
        {'use_space_around_operators': 'yes'},
        {'strip_whitespace': 'yes'},
        {'truncate_strings': 'abc'},
        {'truncate_strings': -5},
        {'truncate_strings': 0},
        {'truncate_strings': 1},
        {'indent_columns': 'yes'},
        {'reindent': 'yes'},
        {'reindent': 2},
        {'reindent_aligned': 'yes'},
        {'indent_after_first': 'yes'},
        {'indent_tabs': 'yes'},
        {'indent_width': 'abc'},
        {'indent_width': None},
        {'indent_width': 0},
        {'indent_width': -1},
        {'wrap_after': 'abc'},
        {'wrap_after': None},
        {'wrap_after': -1},
        {'comma_first': 'yes'},
        {'compact': 'yes'},
        {'right_margin': 'abc'},
        {'right_margin': 9},
        {'right_margin': 0},
    ],
)
def test_format_invalid_options_raise_sqlparse_error(bad_kwargs):
    with pytest.raises(SQLParseError):
        sqlparse.format('SELECT 1', **bad_kwargs)


def test_format_right_margin_boundary():
    # right_margin >= 10 passes option validation, then RightMarginFilter.process raises NotImplementedError
    with pytest.raises(NotImplementedError):
        sqlparse.format('SELECT 1', right_margin=10)
    # Empty input produces 0 statements, so validate_options succeeds and returns ''
    assert sqlparse.format('', right_margin=10) == ''


def test_format_keyword_and_identifier_case():
    sql = 'select MyCol, "QuotedCol", `BacktickCol` from MyTable where id = 1'
    assert sqlparse.format(sql, keyword_case='upper') == (
        'SELECT MyCol, "QuotedCol", `BacktickCol` FROM MyTable WHERE id = 1'
    )
    assert sqlparse.format('SELECT MyCol FROM MyTable', keyword_case='lower') == (
        'select MyCol from MyTable'
    )
    assert sqlparse.format('select a from t left outer join u', keyword_case='capitalize') == (
        'Select a From t Left outer join u'
    )

    # identifier_case transforms unquoted and backtick identifiers, but preserves double-quoted identifiers!
    assert sqlparse.format(sql, identifier_case='lower') == (
        'select mycol, "QuotedCol", `backtickcol` from mytable where id = 1'
    )
    assert sqlparse.format(sql, identifier_case='upper') == (
        'select MYCOL, "QuotedCol", `BACKTICKCOL` from MYTABLE where ID = 1'
    )
    assert sqlparse.format('SELECT myCOL, "KeepMe" FROM myTBL', identifier_case='capitalize') == (
        'SELECT Mycol, "KeepMe" FROM Mytbl'
    )


def test_format_truncate_strings_boundaries_and_custom_char():
    # truncate_strings=2 is minimum allowed; length 2 is NOT truncated, length 3 IS truncated
    assert sqlparse.format("SELECT 'ab', 'abc', 12345", truncate_strings=2) == (
        "SELECT 'ab', 'ab[...]', 12345"
    )
    assert sqlparse.format("SELECT 'abcdef'", truncate_strings='3', truncate_char='..') == (
        "SELECT 'abc..'"
    )


def test_format_strip_comments_and_preserve_hints():
    # Single-line and multiline comments removed, hints kept!
    sql = '/* lead */ SELECT /*+ INDEX(t) */ a/* mid */FROM t -- tail\nWHERE x = 1'
    out = sqlparse.format(sql, strip_comments=True)
    assert '/* lead */' not in out
    assert '/* mid */' not in out
    assert '-- tail' not in out
    assert '/*+ INDEX(t) */' in out
    assert 'a FROM t' in out

    # Single-line hint kept
    out_hint = sqlparse.format('SELECT 1 --+ HINT\nFROM t', strip_comments=True)
    assert '--+ HINT' in out_hint

    # Comment immediately inside '(' does not leave extra leading space inside parens
    assert sqlparse.format('SELECT (/* c */1)', strip_comments=True) == 'SELECT (1)'

    # Input consisting exclusively of comments becomes empty
    assert sqlparse.format('-- c1\n-- c2\n/* c3 */', strip_comments=True) == ''


def test_format_strip_whitespace_and_operators():
    sql = '  SELECT   a ,\n  b   FROM  (  SELECT   1   )  WHERE  x=1+2*3 AND y>=4  '
    assert sqlparse.format(sql, strip_whitespace=True) == (
        'SELECT a, b FROM (SELECT 1) WHERE x=1+2*3 AND y>=4'
    )
    assert sqlparse.format(
        'SELECT a+b*c FROM t WHERE x=1 AND y!=2',
        use_space_around_operators=True,
    ) == 'SELECT a + b * c FROM t WHERE x = 1 AND y != 2'


def test_format_reindent_variants():
    sql = (
        'select a, b, c from t '
        'where x = 1 and y between 2 and 3 or z = 4 '
        'group by a order by b limit 10'
    )
    assert sqlparse.format(sql, keyword_case='upper', reindent=True) == (
        'SELECT a,\n'
        '       b,\n'
        '       c\n'
        'FROM t\n'
        'WHERE x = 1\n'
        '  AND y BETWEEN 2 AND 3\n'
        '  OR z = 4\n'
        'GROUP BY a\n'
        'ORDER BY b\n'
        'LIMIT 10'
    )

    # indent_columns=True automatically enables reindent
    assert sqlparse.format('SELECT a, b, c FROM t', indent_columns=True, indent_width=4) == (
        'SELECT\n'
        '    a,\n'
        '    b,\n'
        '    c\n'
        'FROM t'
    )

    # indent_after_first=True
    assert sqlparse.format(
        'SELECT a, b FROM t WHERE x = 1',
        reindent=True,
        indent_after_first=True,
    ) == (
        'SELECT a,\n'
        '       b\n'
        '  FROM t\n'
        '  WHERE x = 1'
    )

    # indent_tabs=True
    assert sqlparse.format(
        'SELECT a, b FROM t WHERE x = 1',
        reindent=True,
        indent_tabs=True,
    ) == 'SELECT a,\n\tb\nFROM t\nWHERE x = 1'

    # comma_first=True on SELECT list and VALUES
    assert sqlparse.format('SELECT a, b, c FROM t', reindent=True, comma_first=True) == (
        'SELECT a\n     , b\n     , c\nFROM t'
    )
    assert sqlparse.format(
        'INSERT INTO t VALUES (1, 2), (3, 4)',
        reindent=True,
        comma_first=True,
    ) == 'INSERT INTO t\nVALUES (1, 2)\n     , (3, 4)'
    assert sqlparse.format('INSERT INTO t VALUES (1, 2), (3, 4)', reindent=True) == (
        'INSERT INTO t\nVALUES (1, 2),\n       (3, 4)'
    )

    # wrap_after on column list and function parameter list
    assert sqlparse.format(
        'SELECT col_one, col_two, col_three, col_four FROM t',
        reindent=True,
        wrap_after=25,
    ) == 'SELECT col_one, col_two, col_three,\n       col_four\nFROM t'

    fn_wrapped = sqlparse.format(
        'SELECT coalesce(arg_one,arg_two,arg_three,arg_four) FROM t',
        reindent=True,
        wrap_after=20,
    )
    assert '\n' in fn_wrapped
    assert 'arg_three, arg_four' in fn_wrapped

    # CASE with compact=False vs compact=True
    case_sql = 'SELECT CASE WHEN a = 1 THEN 10 WHEN b = 2 THEN 20 ELSE 30 END FROM t'
    assert sqlparse.format(case_sql, reindent=True) == (
        'SELECT CASE\n'
        '           WHEN a = 1 THEN 10\n'
        '           WHEN b = 2 THEN 20\n'
        '           ELSE 30\n'
        '       END\n'
        'FROM t'
    )
    assert sqlparse.format(case_sql, reindent=True, compact=True) == (
        'SELECT CASE WHEN a = 1 THEN 10 WHEN b = 2 THEN 20 ELSE 30 END\nFROM t'
    )

    # Subselect inside parenthesis & multiple statements separated by blank line
    sub_and_multi = sqlparse.format(
        'SELECT * FROM (SELECT a FROM u WHERE id = 1); SELECT 2;',
        reindent=True,
    )
    assert sub_and_multi == (
        'SELECT *\nFROM\n  (SELECT a\n   FROM u\n   WHERE id = 1);\n\nSELECT 2;'
    )


def test_format_reindent_aligned_variants_and_malformed_inputs():
    sql = (
        'SELECT a, b FROM t '
        'LEFT OUTER JOIN u ON t.id = u.id '
        'WHERE x = 1 AND y BETWEEN 2 AND 3 '
        'GROUP BY a, b ORDER BY a'
    )
    assert sqlparse.format(sql, reindent_aligned=True) == (
        'SELECT a,\n'
        '       b\n'
        '  FROM t\n'
        '  LEFT OUTER JOIN u\n'
        '    ON t.id = u.id\n'
        ' WHERE x = 1\n'
        '   AND y BETWEEN 2 AND 3\n'
        ' GROUP BY a,\n'
        '          b\n'
        ' ORDER BY a'
    )

    # CASE alignment in reindent_aligned
    case_sql = 'SELECT CASE WHEN x = 1 THEN 10 WHEN long_col = 2 THEN 20 ELSE 30 END FROM t'
    assert sqlparse.format(case_sql, reindent_aligned=True) == (
        'SELECT CASE WHEN x = 1        THEN 10\n'
        '            WHEN long_col = 2 THEN 20\n'
        '            ELSE 30\n'
        '             END\n'
        '  FROM t'
    )

    # Subquery in reindent_aligned
    sub_aligned = sqlparse.format('SELECT a FROM (SELECT b FROM u)', reindent_aligned=True)
    assert '(\n        SELECT b' in sub_aligned

    # Malformed statements must not raise IndexError or ValueError
    assert sqlparse.format('( as )', reindent=True) == '(as)'
    assert 'CASE' in sqlparse.format(
        'BEGIN CASE WHEN x = 1 THEN 2 END;', reindent_aligned=True
    )


def test_format_output_formats_sql_python_and_php():
    # output_format='sql' leaves plain SQL
    assert sqlparse.format('SELECT 1', output_format='sql') == 'SELECT 1'

    # Single-line Python
    assert sqlparse.format("SELECT 'it\\s', 'a''b'", output_format='python') == (
        "sql = 'SELECT \\'it\\\\s\\', \\'a\\'\\'b\\''"
    )
    # Multi-line + multi-statement Python
    py_out = sqlparse.format(
        'SELECT a FROM t WHERE x = 1; SELECT 2',
        reindent=True,
        output_format='python',
    )
    assert py_out.startswith("sql = ('SELECT a '")
    assert 'sql2 = ' in py_out

    # Single-line PHP: escapes backslash, double quote, and dollar signs ($var, ${x}, {$x})
    php_single = sqlparse.format(
        'SELECT "$var", "${expr}", "{$expr}", "a\\b"',
        output_format='php',
    )
    assert php_single == (
        '$sql = "SELECT \\"\\$var\\", \\"\\${expr}\\", \\"{\\$expr}\\", \\"a\\\\b\\"";'
    )

    # Multi-line + multi-statement PHP
    php_multi = sqlparse.format(
        'SELECT a FROM t WHERE x = 1; SELECT 2',
        reindent=True,
        output_format='php',
    )
    assert php_multi.startswith('$sql  = "SELECT a ";\n$sql .= "FROM t')
    assert '\n$sql2 = ' in php_multi


def test_format_serializer_unquoted_vs_quoted_newlines_and_encoding():
    # Trailing spaces before unquoted newline are stripped and CRLF normalized;
    # trailing spaces before newline INSIDE quoted strings are preserved!
    sql = "SELECT 'keep   \ninside'   \r\nFROM \"also   \nkept\"   "
    formatted = sqlparse.format(sql)
    assert formatted == "SELECT 'keep   \ninside'\nFROM \"also   \nkept\""

    # Escaped quote inside string followed by spaces+newline stays inside string
    sql_esc = "SELECT 'esc\\'   \nin'   \nFROM t"
    assert sqlparse.format(sql_esc) == "SELECT 'esc\\'   \nin'\nFROM t"

    # Unclosed quote treats newline as unquoted and strips trailing whitespace before it
    sql_unclosed = "SELECT 'unclosed   \nnext   "
    assert sqlparse.format(sql_unclosed) == "SELECT 'unclosed\nnext"

    # Encoding parameter
    latin_bytes = "select 'über'".encode('latin-1')
    assert sqlparse.format(latin_bytes, encoding='latin-1', keyword_case='upper') == (
        "SELECT 'über'"
    )
