import sqlparse
from sqlparse import sql
from sqlparse import tokens as T


def test_tokenlist_not_matching_none_start_and_square_brackets_where():
    tl = sql.TokenList([sql.Token(T.Name, 'a')])
    assert tl.token_not_matching(lambda tk: True, None) is None

    # Triggers SquareBrackets._groupable_tokens via unclosed WHERE inside brackets
    stmt = sqlparse.parse('SELECT arr[WHERE x = 1]')[0]
    ident = stmt.token_next_by(i=sql.Identifier)[1]
    sb = [t for t in ident.tokens if isinstance(t, sql.SquareBrackets)][0]
    assert sb.token_next_by(i=sql.Where)[1] is not None


def test_strip_comments_adjacent_to_keyword_and_stripws_nested_where_in_parens():
    # SELECT/*c*/1 has Keyword prev and Integer next -> replaces comment in-place with space
    assert sqlparse.format('SELECT/*c*/1', strip_comments=True) == 'SELECT 1'
    assert sqlparse.format('SELECT-- c\n1', strip_comments=True) == 'SELECT\n1'

    # Trailing whitespace inside Where group at end of Parenthesis
    assert sqlparse.format(
        'SELECT * FROM (SELECT a FROM t WHERE x = 1   )',
        strip_whitespace=True,
    ) == 'SELECT * FROM (SELECT a FROM t WHERE x = 1)'


def test_reindent_edge_cases_comma_first_no_ws_and_multiline_prefix_offsets():
    # Comma-first when input has NO whitespace after commas inserts single space after comma
    assert sqlparse.format('SELECT a,b,c FROM t', reindent=True, comma_first=True) == (
        'SELECT a\n     , b\n     , c\nFROM t'
    )

    # Multiple spaces before identifier list + single-line comments ending in newline before identifier list
    sql_with_comments = 'SELECT  -- first comment\n/* line1\nline2\n*/a, b FROM t'
    out = sqlparse.format(sql_with_comments, reindent=True)
    assert 'a,' in out and 'b' in out and 'FROM t' in out


def test_truncate_strings_doubled_leading_single_quotes():
    # '''abcdef''' is a single String.Single token starting with ''
    out = sqlparse.format("SELECT '''abcdef'''", truncate_strings=3)
    assert out == "SELECT '''ab[...]''"
