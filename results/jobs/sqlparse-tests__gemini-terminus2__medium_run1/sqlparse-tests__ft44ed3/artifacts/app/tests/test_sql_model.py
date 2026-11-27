import pytest

import sqlparse
from sqlparse import sql
from sqlparse import tokens as T


def test_token_attributes_and_normalization():
    kw = sql.Token(T.Keyword.DML, 'select')
    assert kw.value == 'select'
    assert kw.ttype is T.Keyword.DML
    assert kw.parent is None
    assert kw.is_group is False
    assert kw.is_keyword is True
    assert kw.is_whitespace is False
    assert kw.is_newline is False
    assert kw.normalized == 'SELECT'
    assert str(kw) == 'select'
    assert list(kw.flatten()) == [kw]

    name = sql.Token(T.Name, 'MyCol')
    assert name.is_keyword is False
    assert name.normalized == 'MyCol'

    ws = sql.Token(T.Whitespace, '  ')
    assert ws.is_whitespace is True
    assert ws.is_newline is False

    nl = sql.Token(T.Newline, '\n')
    assert nl.is_whitespace is True
    assert nl.is_newline is True

    # Non-string value is coerced via str()
    num = sql.Token(T.Number.Integer, 123)
    assert num.value == '123'
    assert num.normalized == '123'


def test_token_repr_boundaries_and_quotes():
    # Exactly 7 chars: not truncated
    t7 = sql.Token(T.Name, 'abcdefg')
    assert repr(t7).startswith("<Name 'abcdefg' at 0x")

    # 8 chars: truncated to first 6 + '...'
    t8 = sql.Token(T.Name, 'abcdefgh')
    assert repr(t8).startswith("<Name 'abcdef...' at 0x")

    # Whitespace collapsed in repr
    tws = sql.Token(T.Whitespace, ' \n\t ')
    assert repr(tws).startswith("<Whitespace ' ' at 0x")

    # Single-quoted literal uses double quotes around repr value
    tsq = sql.Token(T.String.Single, "'abc'")
    assert repr(tsq).startswith('<Single "\'abc\'" at 0x')


def test_token_match_variants():
    kw = sql.Token(T.Keyword, 'from')
    assert kw.match(T.Keyword, None) is True
    assert kw.match(T.Name, None) is False
    assert kw.match(T.Keyword, 'FROM') is True
    assert kw.match(T.Keyword, 'from') is True
    assert kw.match(T.Keyword, ('SELECT', 'FROM')) is True
    assert kw.match(T.Keyword, ('SELECT', 'WHERE')) is False
    # Subtype vs parent type uses identity (is), not 'in'
    dml = sql.Token(T.Keyword.DML, 'select')
    assert dml.match(T.Keyword.DML, 'SELECT') is True
    assert dml.match(T.Keyword, 'SELECT') is False
    # Regex matching on keyword is case-insensitive and allows partial match
    join_kw = sql.Token(T.Keyword, 'left outer join')
    assert join_kw.match(T.Keyword, r'OUTER\s+JOIN$', regex=True) is True
    assert join_kw.match(T.Keyword, [r'^RIGHT', r'^LEFT'], regex=True) is True
    assert join_kw.match(T.Keyword, [r'^RIGHT', r'^INNER'], regex=True) is False

    # Non-keyword matching is case-sensitive
    ident = sql.Token(T.Name, 'Users')
    assert ident.match(T.Name, 'Users') is True
    assert ident.match(T.Name, 'users') is False
    assert ident.match(T.Name, r'^Use', regex=True) is True
    assert ident.match(T.Name, r'^use', regex=True) is False


def test_token_ancestry_helpers():
    stmt = sqlparse.parse('SELECT count(a) FROM t WHERE x = 1')[0]
    func = stmt.token_next_by(i=sql.Function)[1]
    par = func.token_next_by(i=sql.Parenthesis)[1]
    ident = par.token_next_by(i=sql.Identifier)[1]
    leaf_a = ident.tokens[0]

    assert leaf_a.is_child_of(ident) is True
    assert leaf_a.is_child_of(par) is False
    assert leaf_a.is_child_of(stmt) is False

    assert leaf_a.has_ancestor(ident) is True
    assert leaf_a.has_ancestor(par) is True
    assert leaf_a.has_ancestor(func) is True
    assert leaf_a.has_ancestor(stmt) is True
    assert stmt.has_ancestor(func) is False

    assert leaf_a.within(sql.Identifier) is True
    assert leaf_a.within(sql.Parenthesis) is True
    assert leaf_a.within(sql.Function) is True
    assert leaf_a.within(sql.Statement) is True
    assert leaf_a.within(sql.Where) is False
    assert stmt.within(sql.Statement) is False


def test_tokenlist_navigation_and_offset():
    empty = sql.TokenList()
    assert empty.tokens == []
    assert empty.is_group is True
    assert empty.ttype is None
    assert str(empty) == ''
    assert empty.token_first() is None
    assert empty.get_token_at_offset(0) is None

    stmt = sqlparse.parse('  /* c */ SELECT a, b FROM t')[0]
    assert repr(stmt).startswith("<Statement ' /* c...' at 0x")
    assert list(iter(stmt)) == stmt.tokens
    assert stmt[0] is stmt.tokens[0]
    assert stmt[0:2] == stmt.tokens[0:2]

    # token_first with skip_ws / skip_cm combinations
    assert stmt.token_first(skip_ws=False, skip_cm=False).value == ' '
    assert isinstance(stmt.token_first(skip_ws=True, skip_cm=False), sql.Comment)
    assert stmt.token_first(skip_ws=True, skip_cm=True).normalized == 'SELECT'

    # get_token_at_offset boundaries
    full = str(stmt)
    assert stmt.get_token_at_offset(0).value == ' '
    assert stmt.get_token_at_offset(1).value == ' '
    assert stmt.get_token_at_offset(2).value == '/* c */'
    sel_pos = full.index('SELECT')
    assert stmt.get_token_at_offset(sel_pos).value == 'SELECT'
    assert stmt.get_token_at_offset(sel_pos + 5).value == 'SELECT'
    assert stmt.get_token_at_offset(len(full) - 1).value == 't'
    assert stmt.get_token_at_offset(len(full)) is None
    assert stmt.get_token_at_offset(-1) is None

    # Sublists only yields grouped children
    sublists = list(stmt.get_sublists())
    assert all(s.is_group for s in sublists)
    assert any(isinstance(s, sql.IdentifierList) for s in sublists)


def test_tokenlist_matching_prev_next_and_index():
    stmt = sqlparse.parse('SELECT /* c */ a FROM t WHERE x = 1')[0]
    sel_idx = stmt.token_index(stmt.token_first())
    assert sel_idx == 0

    # token_next / token_prev with skip_ws and skip_cm
    assert stmt.token_next(None) == (None, None)
    assert stmt.token_prev(None) == (None, None)
    assert stmt.token_prev(0) == (None, None)
    assert stmt.token_next(len(stmt.tokens) - 1) == (None, None)

    _, tok_ws = stmt.token_next(0, skip_ws=False, skip_cm=False)
    assert tok_ws.is_whitespace
    c_idx, tok_cm = stmt.token_next(0, skip_ws=True, skip_cm=False)
    assert isinstance(tok_cm, sql.Comment)
    a_idx, tok_a = stmt.token_next(0, skip_ws=True, skip_cm=True)
    assert isinstance(tok_a, sql.Identifier) and str(tok_a) == 'a'

    assert stmt.token_prev(a_idx, skip_ws=True, skip_cm=False)[1] is tok_cm
    assert stmt.token_prev(a_idx, skip_ws=True, skip_cm=True)[1].value == 'SELECT'

    # token_next_by with i, m (tuple and list), t (single and list), idx, end
    w_idx, where = stmt.token_next_by(i=sql.Where)
    assert isinstance(where, sql.Where)
    assert stmt.token_next_by(i=sql.Where, end=w_idx) == (None, None)
    assert stmt.token_next_by(m=[(T.Keyword, 'NOPE'), (T.Keyword, 'FROM')])[1].value == 'FROM'
    assert stmt.token_next_by(t=[T.DDL, T.DML])[1].value == 'SELECT'

    # token_matching and token_not_matching (including multi-function list for closure binding!)
    tlist = sql.TokenList([
        sql.Token(T.Whitespace, ' '),
        sql.Token(T.Keyword, 'SELECT'),
        sql.Token(T.Name, 'col'),
    ])
    assert tlist.token_matching(lambda tk: tk.is_keyword, 0).value == 'SELECT'
    assert tlist.token_matching([lambda tk: False, lambda tk: tk.ttype is T.Name], 0).value == 'col'

    # In token_not_matching([f1, f2], 0): if token[0] fails f1 (f1(tk)==False),
    # not f1(tk) is True -> must match at index 0 even if f2(tk) is True!
    idx_nm, tok_nm = tlist.token_not_matching(
        [lambda tk: tk.is_keyword, lambda tk: tk.is_whitespace], 0
    )
    assert idx_nm == 0 and tok_nm is tlist.tokens[0]

    # token_index with start as int or Token
    t1 = sql.Token(T.Name, 'x')
    t2 = sql.Token(T.Punctuation, ',')
    t3 = sql.Token(T.Name, 'x')
    dup = sql.TokenList([t1, t2, t3])
    assert dup.token_index(t3, start=1) == 2
    assert dup.token_index(t3, start=t2) == 2


def test_tokenlist_mutation_methods():
    t_sel = sql.Token(T.DML, 'SELECT')
    t_ws = sql.Token(T.Whitespace, ' ')
    t_col = sql.Token(T.Name, 'a')
    tl = sql.TokenList([t_sel, t_ws, t_col])

    # insert_before by Token and by index
    t_cm = sql.Token(T.Comment.Multiline, '/*c*/')
    tl.insert_before(t_sel, t_cm)
    assert tl.tokens[0] is t_cm
    assert t_cm.parent is tl

    t_ws0 = sql.Token(T.Whitespace, ' ')
    tl.insert_before(1, t_ws0)
    assert str(tl) == '/*c*/ SELECT a'

    # insert_after with skip_ws=True vs skip_ws=False, and at end of list
    t_distinct = sql.Token(T.Keyword, 'DISTINCT ')
    tl.insert_after(t_sel, t_distinct, skip_ws=True)
    assert str(tl) == '/*c*/ SELECT DISTINCT a'
    assert t_distinct.parent is tl

    t_semi = sql.Token(T.Punctuation, ';')
    tl.insert_after(t_col, t_semi)
    assert str(tl) == '/*c*/ SELECT DISTINCT a;'

    t_hint = sql.Token(T.Whitespace, ' ')
    tl2 = sql.TokenList([sql.Token(T.DML, 'SELECT'), sql.Token(T.Whitespace, '  '), sql.Token(T.Name, 'b')])
    tl2.insert_after(0, t_hint, skip_ws=False)
    assert tl2.tokens[1] is t_hint

    # group_tokens with include_end=True/False and extend=True/False
    g_tokens = [
        sql.Token(T.Name, 'x'),
        sql.Token(T.Punctuation, '.'),
        sql.Token(T.Name, 'y'),
        sql.Token(T.Punctuation, '.'),
        sql.Token(T.Name, 'z'),
    ]
    gtl = sql.TokenList(g_tokens)
    grp = gtl.group_tokens(sql.Identifier, 0, 2, include_end=True)
    assert isinstance(grp, sql.Identifier)
    assert grp.parent is gtl
    assert str(grp) == 'x.y'
    assert all(sub.parent is grp for sub in grp.tokens)

    grp_ext = gtl.group_tokens(sql.Identifier, 0, 2, include_end=True, extend=True)
    assert grp_ext is grp
    assert str(grp_ext) == 'x.y.z'
    assert grp_ext.value == 'x.y.z'
    assert all(sub.parent is grp_ext for sub in grp_ext.tokens)

    gtl2 = sql.TokenList([sql.Token(T.Name, 'a'), sql.Token(T.Name, 'b'), sql.Token(T.Name, 'c')])
    grp_excl = gtl2.group_tokens(sql.TokenList, 0, 2, include_end=False)
    assert str(grp_excl) == 'ab'
    assert len(gtl2.tokens) == 2

    # Base TokenList name helpers default to None / False
    plain = sql.TokenList([sql.Token(T.Punctuation, ';')])
    assert plain.get_real_name() is None
    assert plain.get_alias() is None
    assert plain.get_name() is None
    assert plain.has_alias() is False
    assert plain.get_parent_name() is None


@pytest.mark.parametrize(
    ('sql_text', 'expected_type'),
    [
        ('SELECT * FROM t', 'SELECT'),
        ('  /* lead */ -- line\n select 1', 'SELECT'),
        ('INSERT INTO t VALUES (1)', 'INSERT'),
        ('UPDATE t SET a = 1', 'UPDATE'),
        ('DELETE FROM t', 'DELETE'),
        ('UPSERT INTO t VALUES (1)', 'UPSERT'),
        ('REPLACE INTO t VALUES (1)', 'REPLACE'),
        ('MERGE INTO t USING s ON t.id = s.id', 'MERGE'),
        ('CREATE TABLE t (id INT)', 'CREATE'),
        ('CREATE OR REPLACE VIEW v AS SELECT 1', 'CREATE OR REPLACE'),
        ('ALTER TABLE t ADD COLUMN c INT', 'ALTER'),
        ('DROP TABLE t', 'DROP'),
        ('TRUNCATE TABLE t', 'TRUNCATE'),
        ('WITH cte AS (SELECT 1) SELECT * FROM cte', 'SELECT'),
        ('WITH RECURSIVE cte AS (SELECT 1) UPDATE t SET a = 1', 'UPDATE'),
        ('WITH c1 AS (SELECT 1), c2 AS (SELECT 2) DELETE FROM t', 'DELETE'),
        ('WITH c1 AS (SELECT 1)', 'UNKNOWN'),
        ('GRANT SELECT ON t TO u', 'UNKNOWN'),
        ('BEGIN; ', 'UNKNOWN'),
        ('COMMIT', 'COMMIT'),
        ('SHOW TABLES', 'UNKNOWN'),
    ],
)
def test_statement_get_type(sql_text, expected_type):
    stmt = sqlparse.parse(sql_text)[0]
    assert stmt.get_type() == expected_type


def test_empty_statement_get_type():
    assert sql.Statement([]).get_type() == 'UNKNOWN'


def test_identifier_and_identifier_list_methods():
    stmt = sqlparse.parse(
        'SELECT '
        'col1, '
        'col2 AS alias2, '
        'col3 alias3, '
        '"Schema"."Tbl" AS "Alias4", '
        '`db`.`sch`.`tbl` `alias5`, '
        't.*, '
        'val::numeric AS casted, '
        'arr[1][2], '
        'col_as AS order '
        'FROM tbl '
        'ORDER BY ord1 ASC, ord2 desc, ord3 ASC NULLS LAST'
    )[0]
    id_list = stmt.token_next_by(i=sql.IdentifierList)[1]
    idents = list(id_list.get_identifiers())
    assert len(idents) == 9

    # 0: col1
    assert idents[0].get_real_name() == 'col1'
    assert idents[0].get_alias() is None
    assert idents[0].has_alias() is False
    assert idents[0].get_name() == 'col1'
    assert idents[0].get_parent_name() is None
    assert idents[0].is_wildcard() is False
    assert idents[0].get_typecast() is None
    assert idents[0].get_ordering() is None
    assert list(idents[0].get_array_indices()) == []

    # 1: col2 AS alias2
    assert idents[1].get_real_name() == 'col2'
    assert idents[1].get_alias() == 'alias2'
    assert idents[1].has_alias() is True
    assert idents[1].get_name() == 'alias2'

    # 2: col3 alias3
    assert idents[2].get_real_name() == 'col3'
    assert idents[2].get_alias() == 'alias3'
    assert idents[2].get_name() == 'alias3'

    # 3: "Schema"."Tbl" AS "Alias4" (quotes stripped)
    assert idents[3].get_parent_name() == 'Schema'
    assert idents[3].get_real_name() == 'Tbl'
    assert idents[3].get_alias() == 'Alias4'
    assert idents[3].get_name() == 'Alias4'

    # 4: `db`.`sch`.`tbl` `alias5` (3-part name!)
    assert idents[4].get_parent_name() == 'db'
    assert idents[4].get_real_name() == 'tbl'
    assert idents[4].get_alias() == 'alias5'
    assert idents[4].get_name() == 'alias5'

    # 5: t.*
    assert idents[5].is_wildcard() is True
    assert idents[5].get_parent_name() == 't'
    assert idents[5].get_real_name() == '*'

    # 6: val::numeric AS casted
    assert idents[6].get_typecast() == 'numeric'
    assert idents[6].get_real_name() == 'val'
    assert idents[6].get_alias() == 'casted'

    # 7: arr[1][2]
    indices = list(idents[7].get_array_indices())
    assert len(indices) == 2
    assert [t.value for t in indices[0]] == ['1']
    assert [t.value for t in indices[1]] == ['2']

    # 8: col_as AS select (keyword alias allowed after AS)
    assert idents[8].get_real_name() == 'col_as'
    assert idents[8].get_alias() == 'order'

    # ORDER BY identifiers
    order_kw_idx, _ = stmt.token_next_by(m=(T.Keyword, 'ORDER BY'))
    _, order_list = stmt.token_next(order_kw_idx)
    ord_idents = list(order_list.get_identifiers())
    assert ord_idents[0].get_ordering() == 'ASC'
    assert ord_idents[0].get_real_name() == 'ord1'
    assert ord_idents[1].get_ordering() == 'DESC'
    assert ord_idents[2].get_ordering() == 'ASC NULLS LAST'


def test_function_comparison_comment_and_case_models():
    # Function with 0, 1, multiple parameters, literals, nested function, typed literal, window
    s_fn = sqlparse.parse(
        "SELECT now(), count(x), coalesce(a, 1, 'z', lower(b)) AS c, "
        "sum(v) OVER (PARTITION BY g), rank() OVER win"
    )[0]
    fn_items = list(s_fn.token_next_by(i=sql.IdentifierList)[1].get_identifiers())

    assert isinstance(fn_items[0], sql.Function)
    assert fn_items[0].get_real_name() == 'now'
    assert fn_items[0].get_name() == 'now'
    assert list(fn_items[0].get_parameters()) == []

    assert [ str(p) for p in fn_items[1].get_parameters() ] == ['x']

    # fn_items[2] is Identifier wrapping Function + AS c
    assert isinstance(fn_items[2], sql.Identifier)
    assert fn_items[2].get_real_name() == 'coalesce'
    assert fn_items[2].get_alias() == 'c'
    assert fn_items[2].get_name() == 'c'
    inner_fn = fn_items[2].tokens[0]
    assert [str(p) for p in inner_fn.get_parameters()] == [
        'a', '1', "'z'", 'lower(b)'
    ]

    assert isinstance(fn_items[3], sql.Function)
    win_par = fn_items[3].get_window()
    assert isinstance(win_par, sql.Parenthesis)
    assert str(win_par) == '(PARTITION BY g)'

    assert isinstance(fn_items[4], sql.Function)
    win_named = fn_items[4].get_window()
    assert str(win_named) == 'win'

    # Comparison left and right
    s_cmp = sqlparse.parse('SELECT * FROM t WHERE a >= 10')[0]
    where = s_cmp.token_next_by(i=sql.Where)[1]
    cmp_tok = where.token_next_by(i=sql.Comparison)[1]
    assert str(cmp_tok.left) == 'a'
    assert str(cmp_tok.right) == '10'

    # Comment.is_multiline()
    s_cm1 = sqlparse.parse('/* block */ SELECT 1')[0]
    cm1 = s_cm1.token_next_by(i=sql.Comment)[1]
    assert cm1.is_multiline() is True

    s_cm2 = sqlparse.parse('-- line\nSELECT 1')[0]
    cm2 = s_cm2.token_next_by(i=sql.Comment)[1]
    assert cm2.is_multiline() is False
    assert not sql.Comment([]).is_multiline()

    # Case.get_cases(skip_ws=False vs True)
    s_case = sqlparse.parse('SELECT CASE WHEN x = 1 THEN 10 WHEN x = 2 THEN 20 ELSE 30 END')[0]
    case_tok = s_case.token_next_by(i=sql.Case)[1]
    cases_no_ws = case_tok.get_cases(skip_ws=False)
    cases_skip_ws = case_tok.get_cases(skip_ws=True)
    assert len(cases_skip_ws) == 3
    assert cases_skip_ws[2][0] is None
    assert any(t.is_whitespace for t in cases_no_ws[0][0])
    assert not any(t.is_whitespace for t in cases_skip_ws[0][0])

    # Single TypedLiteral / Literal / nested Function parameter branch in Function.get_parameters
    s_single_params = sqlparse.parse("SELECT f1(1, date '2020-01-01'), f2(42), f3(g(1))")[0]
    sp_fns = list(s_single_params.token_next_by(i=sql.IdentifierList)[1].get_identifiers())
    assert [str(x) for x in sp_fns[0].get_parameters()] == ["1", "date '2020-01-01'"]
    assert isinstance(sp_fns[0].get_parameters()[1], sql.TypedLiteral)
    assert [str(x) for x in sp_fns[1].get_parameters()] == ['42']
    assert [str(x) for x in sp_fns[2].get_parameters()] == ['g(1)']
