import io
import pytest

import sqlparse
from sqlparse import keywords
from sqlparse import tokens as T
from sqlparse.lexer import Lexer


def lex_pairs(sql, encoding=None):
    return list(Lexer.get_default_instance().get_tokens(sql, encoding=encoding))


def test_lexer_singleton_and_custom_configuration(default_lexer):
    lex = Lexer.get_default_instance()
    assert lex is default_lexer
    assert Lexer.get_default_instance() is lex

    # Fresh instance is independent from singleton
    custom = Lexer()
    custom.clear()
    assert list(custom.get_tokens('SELECT')) == [
        (T.Error, 'S'), (T.Error, 'E'), (T.Error, 'L'),
        (T.Error, 'E'), (T.Error, 'C'), (T.Error, 'T'),
    ]
    # Default singleton still works
    assert lex_pairs('SELECT') == [(T.DML, 'SELECT')]

    # Clear singleton and configure custom grammar (extending.rst workflow)
    default_lexer.clear()
    my_regex = (r'ZORDER\s+BY\b', T.Keyword)
    default_lexer.set_SQL_REGEX([my_regex, *list(keywords.SQL_REGEX)])
    default_lexer.add_keywords({'CUSTOMKW': T.Keyword.DDL})
    default_lexer.add_keywords({'CUSTOMKW': T.Keyword, 'BAR': T.Keyword})
    default_lexer.add_keywords(keywords.KEYWORDS_COMMON)

    # First added keyword dictionary wins on lookup
    assert default_lexer.is_keyword('customkw') == (T.Keyword.DDL, 'customkw')
    assert default_lexer.is_keyword('bar') == (T.Keyword, 'bar')
    assert default_lexer.is_keyword('NotAKw') == (T.Name, 'NotAKw')

    stmt = sqlparse.parse('select * from foo zorder by bar;')[0]
    flat = [(t.ttype, t.value) for t in stmt.flatten()]
    assert (T.Keyword, 'zorder by') in flat
    assert (T.Keyword, 'bar') in flat

    # Restore default initialization explicitly and verifyCUSTOMKW reverts to Name
    default_lexer.default_initialization()
    assert default_lexer.is_keyword('CUSTOMKW') == (T.Name, 'CUSTOMKW')


def test_lexer_input_types_and_encodings():
    lex = Lexer.get_default_instance()

    # StringIO (TextIOBase)
    sio = io.StringIO('SELECT 1')
    assert list(lex.get_tokens(sio)) == [
        (T.DML, 'SELECT'), (T.Whitespace, ' '), (T.Number.Integer, '1')
    ]

    # UTF-8 bytes without explicit encoding
    utf8_sql = "SELECT 'café'".encode('utf-8')
    assert list(lex.get_tokens(utf8_sql)) == [
        (T.DML, 'SELECT'), (T.Whitespace, ' '), (T.String.Single, "'café'")
    ]

    # Explicit encoding (latin-1)
    latin1_sql = "SELECT 'café'".encode('latin-1')
    assert list(lex.get_tokens(latin1_sql, encoding='latin-1')) == [
        (T.DML, 'SELECT'), (T.Whitespace, ' '), (T.String.Single, "'café'")
    ]

    # Invalid UTF-8 bytes without encoding falls back to unicode-escape
    raw_invalid_utf8 = b"SELECT '\xff'"
    toks = list(lex.get_tokens(raw_invalid_utf8))
    assert toks[0] == (T.DML, 'SELECT')
    assert toks[2][0] is T.String.Single

    # Invalid non-text/non-stream types raise TypeError
    for bad in (123, None, ['SELECT 1'], {'sql': 'SELECT 1'}):
        with pytest.raises(TypeError):
            list(lex.get_tokens(bad))


@pytest.mark.parametrize(
    ('sql', 'expected'),
    [
        ('-- single comment\nSELECT', [(T.Comment.Single, '-- single comment\n'), (T.DML, 'SELECT')]),
        ('-- eof comment', [(T.Comment.Single, '-- eof comment')]),
        ('-- crlf\r\n1', [(T.Comment.Single, '-- crlf\r\n'), (T.Number.Integer, '1')]),
        ('# mysql comment\n1', [(T.Comment.Single, '# mysql comment\n'), (T.Number.Integer, '1')]),
        ('--+ hint comment\n1', [(T.Comment.Single.Hint, '--+ hint comment\n'), (T.Number.Integer, '1')]),
        ('# + mysql hint\n1', [(T.Comment.Single.Hint, '# + mysql hint\n'), (T.Number.Integer, '1')]),
        ('/* block */', [(T.Comment.Multiline, '/* block */')]),
        ('/* line1\nline2 */', [(T.Comment.Multiline, '/* line1\nline2 */')]),
        ('/*+ INDEX(t idx) */', [(T.Comment.Multiline.Hint, '/*+ INDEX(t idx) */')]),
        ('/* unclosed', [(T.Operator, '/'), (T.Wildcard, '*'), (T.Whitespace, ' '), (T.Name, 'unclosed')]),
    ],
)
def test_lexer_comments_and_hints(sql, expected):
    assert lex_pairs(sql) == expected


def test_delimited_spans_ignore_delimiters_inside_strings_and_single_comments():
    # /* inside single-quoted string must not consume the closing */ of a later comment
    sql1 = "SELECT '/*' AS x, /* real */ 1"
    pairs1 = lex_pairs(sql1)
    assert (T.String.Single, "'/*'") in pairs1
    assert (T.Comment.Multiline, '/* real */') in pairs1

    # /* behind -- comment must not open a multiline comment
    sql2 = '-- /* ignored\nSELECT /* real */ 1'
    pairs2 = lex_pairs(sql2)
    assert pairs2[0] == (T.Comment.Single, '-- /* ignored\n')
    assert (T.Comment.Multiline, '/* real */') in pairs2

    # $$ inside single-quoted string or -- comment must not open dollar quote
    sql3 = "SELECT '$$', $$body$$"
    pairs3 = lex_pairs(sql3)
    assert (T.String.Single, "'$$'") in pairs3
    assert (T.Literal, '$$body$$') in pairs3


@pytest.mark.parametrize(
    ('sql', 'expected'),
    [
        ('$$hello world$$', [(T.Literal, '$$hello world$$')]),
        ('$tag$hello $$ world$tag$', [(T.Literal, '$tag$hello $$ world$tag$')]),
        ('$_1$abc$_1$', [(T.Literal, '$_1$abc$_1$')]),
        ('$ä$unicode tag$ä$', [(T.Literal, '$ä$unicode tag$ä$')]),
        ('$$first$$ $$second$$', [(T.Literal, '$$first$$'), (T.Whitespace, ' '), (T.Literal, '$$second$$')]),
    ],
)
def test_dollar_quoted_literals(sql, expected):
    assert lex_pairs(sql) == expected


def test_dollar_quote_opener_boundary_rules():
    # Preceded by identifier char -> not a dollar-quote opener
    pairs = lex_pairs('foo$$bar$$')
    assert (T.Literal, '$$bar$$') not in pairs
    assert pairs[0][0] is T.Name

    # Unclosed dollar quote falls through without matching Literal
    unclosed = lex_pairs('$tag$never closed')
    assert all(tt is not T.Literal for tt, _ in unclosed)


@pytest.mark.parametrize(
    ('sql', 'expected_ttype'),
    [
        ('0', T.Number.Integer),
        ('42', T.Number.Integer),
        ('-42', T.Number.Integer),
        ('3.14', T.Number.Float),
        ('-3.14', T.Number.Float),
        ('10.', T.Number.Float),
        ('.5', T.Number.Float),
        ('-.05', T.Number.Float),
        ('1e10', T.Number.Float),
        ('1.5E-3', T.Number.Float),
        ('-2.5e4', T.Number.Float),
        ('0x1A', T.Number.Hexadecimal),
        ('-0xFF', T.Number.Hexadecimal),
        ('0xdeadbeef', T.Number.Hexadecimal),
    ],
)
def test_numeric_literals(sql, expected_ttype):
    assert lex_pairs(sql) == [(expected_ttype, sql)]


def test_between_leading_dot_floats_keeps_keyword():
    pairs = lex_pairs('x BETWEEN .03 AND .06')
    assert pairs == [
        (T.Name, 'x'),
        (T.Whitespace, ' '),
        (T.Keyword, 'BETWEEN'),
        (T.Whitespace, ' '),
        (T.Number.Float, '.03'),
        (T.Whitespace, ' '),
        (T.Keyword, 'AND'),
        (T.Whitespace, ' '),
        (T.Number.Float, '.06'),
    ]


@pytest.mark.parametrize(
    ('sql', 'expected'),
    [
        ("'simple'", [(T.String.Single, "'simple'")]),
        ("'it''s'", [(T.String.Single, "'it''s'")]),
        (r"'esc\'quote'", [(T.String.Single, r"'esc\'quote'")]),
        ('"sym"', [(T.String.Symbol, '"sym"')]),
        ('""', [(T.String.Symbol, '""')]),
        ('"a""b"', [(T.String.Symbol, '"a""b"')]),
        ('`col`', [(T.Name, '`col`')]),
        ('`a``b`', [(T.Name, '`a``b`')]),
        ('´col´', [(T.Name, '´col´')]),
        ('´a´´b´', [(T.Name, '´a´´b´')]),
        ('[my col]', [(T.Name, '[my col]')]),
        ('@local_var', [(T.Name, '@local_var')]),
        ('#temp_tbl', [(T.Name, '#temp_tbl')]),
        ('##global_tbl', [(T.Name, '##global_tbl')]),
        ('?', [(T.Name.Placeholder, '?')]),
        ('%s', [(T.Name.Placeholder, '%s')]),
        ('%(id)s', [(T.Name.Placeholder, '%(id)s')]),
        ('$1', [(T.Name.Placeholder, '$1')]),
        (':user_id', [(T.Name.Placeholder, ':user_id')]),
        ('?param', [(T.Name.Placeholder, '?'), (T.Name, 'param')]),
        (r'\dt', [(T.Command, r'\dt')]),
        (':=', [(T.Assignment, ':=')]),
        ('::', [(T.Punctuation, '::')]),
        ('*', [(T.Wildcard, '*')]),
    ],
)
def test_strings_identifiers_placeholders_and_commands(sql, expected):
    assert lex_pairs(sql) == expected


def test_Contextual_keyword_vs_name_rules():
    # Keyword before/after dot becomes Name
    assert lex_pairs('select.order') == [
        (T.Name, 'select'), (T.Punctuation, '.'), (T.Name, 'order')
    ]
    assert lex_pairs('select.from') == [
        (T.Name, 'select'), (T.Punctuation, '.'), (T.Keyword, 'from')
    ]
    # Array subscript after identifier uses Punctuation brackets, not MS-SQL [Name]
    assert lex_pairs('arr[1]') == [
        (T.Name, 'arr'), (T.Punctuation, '['), (T.Number.Integer, '1'), (T.Punctuation, ']')
    ]
    # Regular keyword before '(' becomes Name (function call), EXCEPT CASE/IN/VALUES/USING/FROM/AS
    assert lex_pairs('COUNT(1)')[0] == (T.Name, 'COUNT')
    for kw in ('CASE', 'IN', 'VALUES', 'USING', 'FROM', 'AS'):
        assert lex_pairs(f'{kw}(1)')[0] == (T.Keyword, kw)


@pytest.mark.parametrize(
    ('sql', 'expected_ttype'),
    [
        ('LEFT OUTER JOIN', T.Keyword),
        ('RIGHT JOIN', T.Keyword),
        ('FULL OUTER JOIN', T.Keyword),
        ('CROSS JOIN', T.Keyword),
        ('NATURAL JOIN', T.Keyword),
        ('STRAIGHT_JOIN', T.Keyword),
        ('END IF', T.Keyword),
        ('END LOOP', T.Keyword),
        ('END WHILE', T.Keyword),
        ('END FOR', T.Keyword),
        ('END CASE', T.Keyword),
        ('IF EXISTS', T.Keyword),
        ('IF NOT EXISTS', T.Keyword),
        ('NOT NULL', T.Keyword),
        ('ASC', T.Keyword.Order),
        ('DESC', T.Keyword.Order),
        ('ASC NULLS FIRST', T.Keyword.Order),
        ('DESC NULLS LAST', T.Keyword.Order),
        ('NULLS FIRST', T.Keyword.Order),
        ('NULLS LAST', T.Keyword.Order),
        ('UNION ALL', T.Keyword),
        ('CREATE', T.Keyword.DDL),
        ('CREATE OR REPLACE', T.Keyword.DDL),
        ('DOUBLE PRECISION', T.Name.Builtin),
        ('GROUP BY', T.Keyword),
        ('ORDER BY', T.Keyword),
        ('PRIMARY KEY', T.Keyword),
        ('HANDLER FOR', T.Keyword),
        ('GO 10', T.Keyword),
        ('LATERAL VIEW EXPLODE', T.Keyword),
        ('LATERAL VIEW POSEXPLODE', T.Keyword),
        ("AT TIME ZONE 'UTC'", T.Keyword.TZCast),
        ('LIKE', T.Operator.Comparison),
        ('NOT LIKE', T.Operator.Comparison),
        ('ILIKE', T.Operator.Comparison),
        ('NOT ILIKE', T.Operator.Comparison),
        ('RLIKE', T.Operator.Comparison),
        ('REGEXP', T.Operator.Comparison),
        ('NOT REGEXP', T.Operator.Comparison),
        ('REGEXP BINARY', T.Operator.Comparison),
        ('NOT REGEXP BINARY', T.Operator.Comparison),
        ('->', T.Operator),
        ('->>', T.Operator),
        ('#>', T.Operator),
        ('#>>', T.Operator),
        ('@>', T.Operator),
        ('<@', T.Operator),
        ('#-', T.Operator),
        ('<=', T.Operator.Comparison),
        ('<>', T.Operator.Comparison),
        ('!=', T.Operator.Comparison),
    ],
)
def test_compound_keywords_and_operators(sql, expected_ttype):
    assert lex_pairs(sql) == [(expected_ttype, sql)]


@pytest.mark.parametrize(
    ('word', 'expected_ttype'),
    [
        # KEYWORDS_COMMON
        ('SELECT', T.Keyword.DML),
        ('UPSERT', T.Keyword.DML),
        ('MERGE', T.Keyword.DML),
        ('TRUNCATE', T.Keyword.DDL),
        ('GRANT', T.Keyword.DCL),
        ('REVOKE', T.Keyword.DCL),
        # KEYWORDS_ORACLE
        ('ARCHIVELOG', T.Keyword),
        # KEYWORDS_MYSQL
        ('ROW', T.Keyword),
        # KEYWORDS_PLPGSQL (and precedence over KEYWORDS for CHARACTER)
        ('CONFLICT', T.Keyword),
        ('ATTACH', T.Keyword),
        ('DETACH', T.Keyword),
        ('CHARACTER', T.Keyword),
        # KEYWORDS_HQL (and precedence over KEYWORDS for MAP / TIMESTAMP)
        ('EXPLODE', T.Keyword),
        ('MAP', T.Name.Builtin),
        ('TIMESTAMP', T.Name.Builtin),
        # KEYWORDS_MSACCESS
        ('DISTINCTROW', T.Keyword),
        # KEYWORDS_SNOWFLAKE
        ('QUALIFY', T.Keyword),
        ('GSCLUSTER', T.Keyword),
        ('VARIANT', T.Name.Builtin),
        # KEYWORDS_BIGQUERY
        ('ASSERT_ROWS_MODIFIED', T.Keyword),
        ('TABLESAMPLE', T.Keyword),
        ('BIGNUMERIC', T.Name.Builtin),
        # KEYWORDS base
        ('ABORT', T.Keyword),
        ('ROW_FORMAT', T.Keyword),
        ('MATERIALIZED', T.Keyword),
        ('WITH', T.Keyword.CTE),
        ('RECURSIVE', T.Keyword),
    ],
)
def test_all_dialect_keyword_dictionaries_loaded(word, expected_ttype):
    assert lex_pairs(word) == [(expected_ttype, word)]
    assert lex_pairs(word.lower()) == [(expected_ttype, word.lower())]
