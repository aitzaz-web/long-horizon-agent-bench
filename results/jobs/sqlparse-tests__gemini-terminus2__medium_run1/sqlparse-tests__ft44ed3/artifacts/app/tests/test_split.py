import pytest

import sqlparse


def test_split_empty_and_whitespace_only():
    assert sqlparse.split('') == []
    assert sqlparse.split('   \n\t  \r\n ') == []


def test_split_basic_and_strip_semicolon():
    sql = 'SELECT 1; SELECT 2;'
    assert sqlparse.split(sql) == ['SELECT 1;', 'SELECT 2;']
    assert sqlparse.split(sql, strip_semicolon=True) == ['SELECT 1', 'SELECT 2']

    # Without trailing semicolon on last statement
    assert sqlparse.split('SELECT 1; SELECT 2') == ['SELECT 1;', 'SELECT 2']
    assert sqlparse.split('SELECT 1; SELECT 2', strip_semicolon=True) == [
        'SELECT 1', 'SELECT 2'
    ]

    # Multiple trailing semicolons / whitespace stripped when strip_semicolon=True
    assert sqlparse.split('SELECT 1;   \n', strip_semicolon=True) == ['SELECT 1']


def test_split_encoding():
    raw = "SELECT 'ü'; SELECT 'ä';".encode('latin-1')
    assert sqlparse.split(raw, encoding='latin-1') == [
        "SELECT 'ü';",
        "SELECT 'ä';",
    ]


def test_split_ignores_semicolons_in_strings_comments_and_parens():
    sql = (
        "SELECT 'a;b', \"c;d\", `e;f`, $$g;h$$, $tag$i;j$tag$;\n"
        "-- comment with ; inside\n"
        "SELECT /* block ; comment */ 1;\n"
        "CREATE RULE r AS ON INSERT TO t DO (INSERT INTO a VALUES (1); INSERT INTO b VALUES (2));"
    )
    parts = sqlparse.split(sql)
    assert len(parts) == 3
    assert parts[0] == "SELECT 'a;b', \"c;d\", `e;f`, $$g;h$$, $tag$i;j$tag$;"
    assert parts[1].endswith('SELECT /* block ; comment */ 1;')
    assert parts[2].startswith('CREATE RULE r')


def test_split_trailing_single_line_comment_attachment():
    sql = 'SELECT 1; -- inline comment\nSELECT 2;'
    parts = sqlparse.split(sql)
    assert parts == ['SELECT 1; -- inline comment', 'SELECT 2;']

    sql_block = 'SELECT 1; /* next comment */ SELECT 2;'
    parts_block = sqlparse.split(sql_block)
    assert parts_block == ['SELECT 1;', '/* next comment */ SELECT 2;']


def test_split_unmatched_closing_paren_recovery():
    # Extra ')' must not drive parenthesis level negative and break subsequent splitting
    sql = 'SELECT ); SELECT (1; 2); SELECT 3;'
    parts = sqlparse.split(sql)
    assert parts == ['SELECT );', 'SELECT (1; 2);', 'SELECT 3;']


@pytest.mark.parametrize(
    'begin_stmt',
    [
        'BEGIN;',
        'begin;',
        'BEGIN /* comment */;',
        'BEGIN -- comment\n;',
        'BEGIN TRANSACTION;',
        'BEGIN WORK;',
        'BEGIN DEFERRED;',
        'BEGIN IMMEDIATE;',
        'BEGIN EXCLUSIVE;',
    ],
)
def test_split_transaction_begin_variants(begin_stmt):
    sql = f'{begin_stmt} SELECT 1; COMMIT;'
    parts = sqlparse.split(sql)
    assert len(parts) == 3
    assert parts[0] == begin_stmt
    assert parts[1] == 'SELECT 1;'
    assert parts[2] == 'COMMIT;'


def test_split_begin_end_procedural_blocks():
    sql = (
        'BEGIN '
        'INSERT INTO t VALUES (1); '
        'UPDATE t SET x = 2; '
        'END; '
        'SELECT * FROM t;'
    )
    parts = sqlparse.split(sql)
    assert len(parts) == 2
    assert parts[0].startswith('BEGIN')
    assert parts[0].endswith('END;')
    assert parts[1] == 'SELECT * FROM t;'


def test_split_nested_begin_end_blocks():
    sql = (
        'BEGIN '
        '  INSERT INTO a VALUES (1); '
        '  BEGIN '
        '    INSERT INTO b VALUES (2); '
        '  END; '
        '  INSERT INTO c VALUES (3); '
        'END; '
        'SELECT 1;'
    )
    parts = sqlparse.split(sql)
    assert len(parts) == 2
    assert parts[1] == 'SELECT 1;'


def test_split_create_declare_begin_end():
    sql = (
        'CREATE OR REPLACE FUNCTION foo() RETURNS void AS '
        'DECLARE '
        '  v_x INT := 1; '
        '  v_y INT := 2; '
        'BEGIN '
        '  PERFORM v_x + v_y; '
        'END; '
        'SELECT foo();'
    )
    parts = sqlparse.split(sql)
    assert len(parts) == 2
    assert parts[0].startswith('CREATE OR REPLACE FUNCTION')
    assert parts[0].endswith('END;')
    assert parts[1] == 'SELECT foo();'


def test_split_control_structures_inside_begin_block():
    # IF ... END IF, IF EXISTS / IF NOT EXISTS, CASE ... END, CASE ... END CASE,
    # FOR ... LOOP ... END LOOP, FOR ... DO ... END FOR,
    # WHILE ... LOOP ... END LOOP, WHILE ... DO ... END WHILE, LOOP ... END LOOP
    sql = (
        'BEGIN '
        '  DROP TABLE IF EXISTS tmp1; '
        '  CREATE TABLE IF NOT EXISTS tmp1 (id INT); '
        '  IF x > 0 THEN '
        '    INSERT INTO tmp1 VALUES (1); '
        '  END IF; '
        '  CASE x WHEN 1 THEN INSERT INTO tmp1 VALUES (2); END CASE; '
        '  SELECT CASE WHEN a = 1 THEN 10 ELSE 20 END, '
        '         CASE WHEN b = 1 THEN 30 ELSE 40 END FROM tmp1; '
        '  FOR i IN 1..3 LOOP '
        '    INSERT INTO tmp1 VALUES (i); '
        '  END LOOP; '
        '  FOR j IN 1..2 DO '
        '    INSERT INTO tmp1 VALUES (j); '
        '  END FOR; '
        '  WHILE x < 5 LOOP '
        '    SET x = x + 1; '
        '  END LOOP; '
        '  WHILE y < 5 DO '
        '    SET y = y + 1; '
        '  END WHILE; '
        '  LOOP '
        '    EXIT; '
        '  END LOOP; '
        'END; '
        'SELECT * FROM tmp1;'
    )
    parts = sqlparse.split(sql)
    assert len(parts) == 2
    assert parts[0].startswith('BEGIN')
    assert parts[0].endswith('END;')
    assert parts[1] == 'SELECT * FROM tmp1;'


def test_split_for_without_loop_resets_on_semicolon_inside_begin():
    # 'FOR UPDATE;' has FOR followed by ';' rather than LOOP/DO, so it must not open a FOR block
    sql = (
        'BEGIN '
        '  SELECT * FROM t FOR UPDATE; '
        '  UPDATE t SET a = 1; '
        'END; '
        'SELECT 2;'
    )
    parts = sqlparse.split(sql)
    assert len(parts) == 2
    assert parts[1] == 'SELECT 2;'


def test_split_tsql_go_batch_separator():
    sql = 'SELECT 1\nGO\nSELECT 2\nGO 5\nSELECT 3'
    parts = sqlparse.split(sql)
    assert parts == ['SELECT 1\nGO', 'SELECT 2\nGO 5', 'SELECT 3']

    # Lowercase 'go' is not treated as T-SQL batch separator
    assert sqlparse.split('SELECT 1\ngo\nSELECT 2') == ['SELECT 1\ngo\nSELECT 2']


def test_split_begin_tran_and_distributed_with_custom_keywords(default_lexer):
    from sqlparse import tokens as T

    default_lexer.add_keywords({'TRAN': T.Keyword, 'DISTRIBUTED': T.Keyword})
    assert sqlparse.split('BEGIN TRAN; SELECT 1;') == ['BEGIN TRAN;', 'SELECT 1;']
    assert sqlparse.split('BEGIN DISTRIBUTED; SELECT 1;') == [
        'BEGIN DISTRIBUTED;', 'SELECT 1;'
    ]
