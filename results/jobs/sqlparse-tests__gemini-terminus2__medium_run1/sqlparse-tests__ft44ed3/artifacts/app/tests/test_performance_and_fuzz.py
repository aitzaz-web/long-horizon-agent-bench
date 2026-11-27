import io
from hypothesis import given, settings, strategies as st

import sqlparse


def test_scaling_unclosed_quotes_in_format():
    # Regression guard for O(n^2) unclosed quote scanning in split_unquoted_newlines
    dq = '"\\' * 4000
    assert sqlparse.format(dq) == dq

    sq = 'SELECT ' + "\\'" * 4000
    assert sqlparse.format(sq) == sq


def test_scaling_unclosed_delimiters_in_lexer(grouping_limits):
    # Regression guard for O(n^2) unclosed dollar-quote and multiline comment scanning
    grouping_limits.MAX_GROUPING_TOKENS = None
    dq_openers = ' '.join(f'$a{i}$x' for i in range(1500))
    parsed_dq = sqlparse.parse(dq_openers)
    assert len(parsed_dq) == 1
    assert str(parsed_dq[0]) == dq_openers

    mc_openers = ' '.join(f'/* c{i}' for i in range(1500))
    parsed_mc = sqlparse.parse(mc_openers)
    assert len(parsed_mc) == 1
    assert str(parsed_mc[0]) == mc_openers


def test_scaling_comment_only_statements():
    # Regression guard for O(n^2) comment grouping
    comments = '-- c\n' * 2500
    parsed = sqlparse.parse(comments)
    assert len(parsed) == 1
    assert sqlparse.format(comments, strip_comments=True) == ''


def test_scaling_reindent_tuple_lists():
    # Regression guard for O(n^2) _current_line_len / _get_offset in ReindentFilter
    in_tuples = ', '.join(f'({i}, {i * 2})' for i in range(400))
    in_sql = f'SELECT a FROM t WHERE (c1, c2) IN ({in_tuples})'
    out_in = sqlparse.format(in_sql, reindent=True)
    assert 'WHERE' in out_in

    val_tuples = ', '.join(f'({i})' for i in range(600))
    val_sql = f'INSERT INTO t VALUES {val_tuples}'
    out_val = sqlparse.format(val_sql, reindent=True)
    assert out_val.startswith('INSERT INTO t\nVALUES (0),')


def _assert_tree_parent_invariants(node):
    for child in node.tokens:
        assert child.parent is node
        if child.is_group:
            _assert_tree_parent_invariants(child)


_sql_fragments = st.sampled_from([
    'SELECT', 'FROM', 'WHERE', 'AND', 'OR', 'CASE', 'WHEN', 'THEN', 'ELSE', 'END',
    'JOIN', 'LEFT OUTER JOIN', 'GROUP BY', 'ORDER BY', 'ASC', 'DESC', 'NULL',
    'AS', 'VALUES', 'INSERT INTO', 'UPDATE', 'SET', 'BEGIN', 'COMMIT',
    'a', 'b', 't.c', '"Quoted"', '`bt`', "'str'", "'a''b'", '$$dlr$$',
    '1', '3.14', '.5', '0x1F', '+', '-', '*', '/', '=', '!=', '::', ':=',
    '(', ')', '[1]', ',', ';', ' ', '\n', '/* c */', '-- lc\n',
])


@settings(max_examples=80, deadline=None)
@given(st.lists(_sql_fragments, min_size=0, max_size=25).map(''.join))
def test_hypothesis_parse_roundtrip_and_tree_invariants(sql_text):
    stmts = sqlparse.parse(sql_text)
    stream_stmts = tuple(sqlparse.parsestream(io.StringIO(sql_text)))
    assert len(stmts) == len(stream_stmts)
    for s1, s2 in zip(stmts, stream_stmts):
        assert str(s1) == str(s2)
        assert s1.parent is None
        _assert_tree_parent_invariants(s1)

    if not sql_text or sql_text.isspace():
        assert stmts == ()
    else:
        reconstructed = ''.join(str(s) for s in stmts)
        # StatementSplitter drops only trailing whitespace-only tail after a statement
        assert sql_text.startswith(reconstructed)
        assert sql_text[len(reconstructed):].isspace() or sql_text[len(reconstructed):] == ''
