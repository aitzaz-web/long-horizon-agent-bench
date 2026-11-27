import io
import types
import pytest

import sqlparse
from sqlparse import sql
from sqlparse import tokens as T
from sqlparse.exceptions import SQLParseError


def test_parse_and_parsestream_basics_and_encoding():
    assert sqlparse.parse('') == ()
    assert sqlparse.parse('   \n\t ') == ()

    res = sqlparse.parse('SELECT 1; SELECT 2;')
    assert isinstance(res, tuple)
    assert len(res) == 2
    assert all(isinstance(s, sql.Statement) for s in res)
    assert [str(s) for s in res] == ['SELECT 1;', ' SELECT 2;'] or [
        str(s).strip() for s in res
    ] == ['SELECT 1;', 'SELECT 2;']

    stream = io.StringIO('SELECT 1; SELECT 2;')
    gen = sqlparse.parsestream(stream)
    assert isinstance(gen, types.GeneratorType)
    stream_stmts = list(gen)
    assert [str(s) for s in stream_stmts] == [str(s) for s in res]

    raw = "SELECT 'ñ';".encode('latin-1')
    assert str(sqlparse.parse(raw, encoding='latin-1')[0]) == "SELECT 'ñ';"
    assert str(next(sqlparse.parsestream(raw, encoding='latin-1'))) == "SELECT 'ñ';"


def test_group_matching_constructs():
    # Parenthesis & SquareBrackets
    s_par = sqlparse.parse('SELECT (a + b)')[0]
    assert s_par.token_next_by(i=sql.Parenthesis)[1] is not None
    s_br = sqlparse.parse('SELECT col, arr[0]')[0]
    items = list(s_br.token_next_by(i=sql.IdentifierList)[1].get_identifiers())
    assert isinstance(items[1], sql.Identifier)
    assert any(isinstance(t, sql.SquareBrackets) for t in items[1].tokens)

    # Case
    s_case = sqlparse.parse('SELECT CASE WHEN a = 1 THEN 2 ELSE 3 END')[0]
    assert s_case.token_next_by(i=sql.Case)[1] is not None

    # If, For, Foreach inside BEGIN ... END block
    s_if = sqlparse.parse('BEGIN IF x = 1 THEN SELECT 1; END IF; END;')[0]
    assert s_if.token_first().token_next_by(i=sql.If)[1] is not None

    s_for = sqlparse.parse('BEGIN FOR rec IN SELECT 1 LOOP PERFORM 1; END LOOP; END;')[0]
    assert s_for.token_first().token_next_by(i=sql.For)[1] is not None
    s_foreach = sqlparse.parse('BEGIN FOREACH x IN ARRAY arr LOOP PERFORM x; END LOOP; END;')[0]
    assert s_foreach.token_first().token_next_by(i=sql.For)[1] is not None

    # Begin
    s_begin = sqlparse.parse('BEGIN SELECT 1; END;')[0]
    assert isinstance(s_begin.token_first(), sql.Begin)


@pytest.mark.parametrize(
    'closer',
    [
        'ORDER BY a',
        'GROUP BY a',
        'LIMIT 5',
        'UNION SELECT 1',
        'UNION ALL SELECT 1',
        'EXCEPT SELECT 1',
        'INTERSECT SELECT 1',
        'HAVING count(*) > 1',
        'RETURNING id',
        'INTO out_var',
    ],
)
def test_where_clause_closing_keywords(closer):
    stmt = sqlparse.parse(f'SELECT a FROM t WHERE x = 1 {closer}')[0]
    where = stmt.token_next_by(i=sql.Where)[1]
    assert where is not None
    assert str(where).strip() == 'WHERE x = 1'
    assert closer.split()[0] not in str(where)


def test_where_clause_until_end_or_subquery_paren():
    s1 = sqlparse.parse('SELECT a FROM t WHERE x = 1 AND y = 2')[0]
    w1 = s1.token_next_by(i=sql.Where)[1]
    assert str(w1) == 'WHERE x = 1 AND y = 2'

    s2 = sqlparse.parse('SELECT * FROM (SELECT a FROM t WHERE x = 1) sub')[0]
    ident = s2.token_next_by(i=sql.Identifier)[1]
    par = ident.tokens[0]
    assert isinstance(par, sql.Parenthesis)
    w2 = par.token_next_by(i=sql.Where)[1]
    assert str(w2) == 'WHERE x = 1'
    assert par.tokens[-1].value == ')'


@pytest.mark.parametrize(
    'expr',
    [
        "DATE '2020-01-01'",
        "TIMESTAMP '2020-01-01 12:30:00'",
        "INTERVAL '2' DAY",
        "INTERVAL '3' HOUR",
        "INTERVAL '4' MINUTE",
        "INTERVAL '5' MONTH",
        "INTERVAL '6' SECOND",
        "INTERVAL '7' YEAR",
    ],
)
def test_group_typed_literals_and_interval_extensions(expr):
    stmt = sqlparse.parse(f'SELECT {expr}')[0]
    tl = stmt.token_next_by(i=sql.TypedLiteral)[1]
    assert tl is not None
    assert str(tl) == expr


def test_group_period_json_operators_typecasts_and_tzcasts():
    # Period and trailing period
    s_dot = sqlparse.parse('SELECT sch.tbl.col, incomplete. FROM sch.tbl')[0]
    id_list = s_dot.token_next_by(i=sql.IdentifierList)[1]
    ids = list(id_list.get_identifiers())
    assert isinstance(ids[0], sql.Identifier) and str(ids[0]) == 'sch.tbl.col'
    assert isinstance(ids[1], sql.Identifier) and str(ids[1]) == 'incomplete.'

    # JSON -> and ->> grouped as Identifier
    s_json = sqlparse.parse("SELECT payload->'user', payload->>'name' FROM events")[0]
    j_ids = list(s_json.token_next_by(i=sql.IdentifierList)[1].get_identifiers())
    assert [str(j) for j in j_ids] == ["payload->'user'", "payload->>'name'"]
    assert all(isinstance(j, sql.Identifier) for j in j_ids)

    # Typecast :: and TZCast AT TIME ZONE
    s_tz = sqlparse.parse("SELECT created_at::timestamptz AT TIME ZONE 'UTC' AS ts")[0]
    tz_id = s_tz.token_next_by(i=sql.Identifier)[1]
    assert str(tz_id) == "created_at::timestamptz AT TIME ZONE 'UTC' AS ts"
    assert tz_id.get_alias() == 'ts'


def test_group_operations_comparisons_assignments_and_values():
    # Arithmetic operations including '*' reclassified from Wildcard to Operator
    s_op = sqlparse.parse('SELECT a * b + c, CURRENT_DATE - 1, CURRENT_TIME, CURRENT_TIMESTAMP')[0]
    id_list = s_op.token_next_by(i=sql.IdentifierList)[1]
    op = list(id_list.get_identifiers())[0]
    assert isinstance(op, sql.Operation)
    assert str(op) == 'a * b + c'
    flat_star = [t for t in op.flatten() if t.value == '*'][0]
    assert flat_star.ttype is T.Operator

    op_date = list(id_list.get_identifiers())[1]
    assert isinstance(op_date, sql.Operation)
    assert str(op_date) == 'CURRENT_DATE - 1'

    # Comparison with NULL and numbers/identifiers
    s_cmp = sqlparse.parse('SELECT * FROM t WHERE a = NULL AND b != 5')[0]
    where = s_cmp.token_next_by(i=sql.Where)[1]
    cmps = [t for t in where.tokens if isinstance(t, sql.Comparison)]
    assert [str(c) for c in cmps] == ['a = NULL', 'b != 5']

    # Assignment ':='
    s_assign = sqlparse.parse('total := a + 1;')[0]
    assign = s_assign.token_next_by(i=sql.Assignment)[1]
    assert assign is not None
    assert str(assign) == 'total := a + 1;'

    # Values
    s_val = sqlparse.parse('INSERT INTO t (a, b) VALUES (1, 2), (3, 4)')[0]
    vals = s_val.token_next_by(i=sql.Values)[1]
    assert vals is not None
    assert str(vals) == 'VALUES (1, 2), (3, 4)'


def test_group_as_aliased_and_create_table_function_distinction():
    # NULL AS alias and number alias
    s_null = sqlparse.parse('SELECT NULL AS empty_col, 1 one, (SELECT 2) two')[0]
    ids = list(s_null.token_next_by(i=sql.IdentifierList)[1].get_identifiers())
    assert all(isinstance(i, sql.Identifier) for i in ids)
    assert ids[0].get_alias() == 'empty_col'
    assert ids[1].get_alias() == 'one'
    assert ids[2].get_alias() == 'two'

    # CREATE TABLE foo (id int) must NOT group 'foo (id int)' as Function
    s_ct = sqlparse.parse('CREATE TABLE foo (id INT, name VARCHAR(20))')[0]
    assert s_ct.token_next_by(i=sql.Function) == (None, None)
    assert s_ct.token_next_by(i=sql.Parenthesis)[1] is not None

    # CREATE TABLE foo as SELECT my_func(1) (lowercase 'as') MUST group my_func(1) as Function!
    s_ctas = sqlparse.parse('CREATE TABLE foo as SELECT my_func(1)')[0]
    fn = s_ctas.token_next_by(i=sql.Function)[1]
    assert fn is not None
    assert str(fn) == 'my_func(1)'

    # ALTER TABLE foo ROW_FORMAT=DYNAMIC keeps table name separate from ROW_FORMAT
    s_alter = sqlparse.parse('ALTER TABLE foo ROW_FORMAT=DYNAMIC')[0]
    ident = s_alter.token_next_by(i=sql.Identifier)[1]
    assert str(ident) == 'foo'


def test_delimiter_tokens_never_absorbed_into_inner_groups():
    for raw, cls, open_s, close_s in [
        ('( as )', sql.Parenthesis, '(', ')'),
        ('[[ as ]]', sql.SquareBrackets, '[', ']'),
        ('CASE AS END', sql.Case, 'CASE', 'END'),
    ]:
        stmt = sqlparse.parse(raw)[0]
        grp = stmt.token_first()
        assert isinstance(grp, cls)
        assert grp.tokens[0].value == open_s
        assert grp.tokens[-1].value == close_s


def test_grouping_depth_and_token_limits_and_recursion_guard(grouping_limits):
    assert grouping_limits.MAX_GROUPING_DEPTH == 100
    assert grouping_limits.MAX_GROUPING_TOKENS == 10000

    # Depth boundary check
    grouping_limits.MAX_GROUPING_DEPTH = 4
    # 4 nested parens -> max depth 4 passes
    nested_ok = '(' * 4 + '1' + ')' * 4
    assert str(sqlparse.parse(nested_ok)[0]) == nested_ok

    # 5 nested parens -> depth 5 > 4 raises SQLParseError
    nested_fail = '(' * 5 + '1' + ')' * 5
    with pytest.raises(SQLParseError, match='Maximum grouping depth exceeded'):
        sqlparse.parse(nested_fail)

    # Token count boundary check
    grouping_limits.MAX_GROUPING_DEPTH = 100
    grouping_limits.MAX_GROUPING_TOKENS = 5
    # '1 + 2' has 5 tokens: ['1', ' ', '+', ' ', '2'] -> passes
    assert str(sqlparse.parse('1 + 2')[0]) == '1 + 2'
    # '1 + 2 ' has 6 tokens -> exceeds 5 -> raises SQLParseError
    with pytest.raises(SQLParseError, match='Maximum number of tokens exceeded'):
        sqlparse.parse('1 + 2 ')

    # Disabling limits with None allows exceeding small counts,
    # while extreme nesting hits RecursionError converted to SQLParseError
    grouping_limits.MAX_GROUPING_DEPTH = None
    grouping_limits.MAX_GROUPING_TOKENS = None
    assert str(sqlparse.parse(nested_fail)[0]) == nested_fail

    extreme = '(' * 1500 + '1' + ')' * 1500
    with pytest.raises(SQLParseError, match='Maximum recursion depth exceeded'):
        sqlparse.parse(extreme)
