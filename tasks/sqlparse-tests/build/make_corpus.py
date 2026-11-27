"""Build the SQL corpus used to check equivalence and to find live mutants (host only).

  python make_corpus.py ORIGINAL_REPO_DIR OUT.json

Sources: every string literal in the maintainers' tests that looks like SQL,
the SQL files in tests/files, and generated statements (random combinations
of clauses, comments, quoting, CASE/IF blocks, functions, typecasts, window
functions, procedural BEGIN/END blocks). The corpus lives only on the
grading side; it is never in the agent's image.
"""

import ast
import json
import random
import sys
from pathlib import Path

KW = ('select', 'from', 'where', 'insert', 'update', 'delete', 'create', 'with', 'join',
      'alter', 'drop', 'begin', 'declare', 'case', 'values', 'order', 'group')


def from_tests(repo):
    out = []
    for p in sorted((repo / 'tests').rglob('*.py')):
        for node in ast.walk(ast.parse(p.read_text())):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                s = node.value
                if len(s) >= 6 and any(k in s.lower() for k in KW) and len(s) < 5000:
                    out.append(s)
    for p in sorted((repo / 'tests' / 'files').glob('*.sql')):
        txt = p.read_text(errors='replace')
        if len(txt) < 20000:
            out.append(txt)
    return out


def generated(n, seed):
    r = random.Random(seed)
    idents = ['a', 'b', 'foo', 'bar.baz', '"Quoted Col"', '`tick`', '[br]', 't1.x', 's.t.c',
              'col_1', 'x::int', 'y::text[]', 'max(z)', 'count(*)', 'coalesce(a, 0)']
    tables = ['t', 'foo f', 'bar AS b', 'schema1.tbl', '"My Table"', '(select 1) sub',
              'generate_series(1, 10) g(n)']
    conds = ['a = 1', 'b <> \'x\'', 'c IS NULL', 'd IS NOT NULL', 'e IN (1, 2, 3)',
             'f LIKE \'%a%\'', 'g BETWEEN 1 AND 2', 'h >= 0.5e3', 'NOT i', 'j = :param',
             'k = $1', 'l = ?', 'm ~ \'^a\'', 'x.y = z.w', "n = 'it''s'", 'o = E\'\\n\'']
    comments = ['', ' -- trailing comment', ' /* block */', '\n-- line\n', ' # hash\n',
                ' /*+ hint */']

    def select():
        cols = ', '.join(r.sample(idents, r.randint(1, 4)))
        if r.random() < 0.2:
            cols += ', CASE WHEN a > 1 THEN \'x\' WHEN b THEN 2 ELSE NULL END AS c'
        if r.random() < 0.15:
            cols += ', row_number() OVER (PARTITION BY a ORDER BY b DESC) rn'
        s = f'SELECT {"DISTINCT " if r.random() < 0.2 else ""}{cols} FROM {r.choice(tables)}'
        if r.random() < 0.4:
            s += f' {r.choice(["JOIN", "LEFT JOIN", "LEFT OUTER JOIN", "CROSS JOIN", "INNER JOIN"])} ' \
                 f'{r.choice(tables)} ON a.id = b.id'
        if r.random() < 0.7:
            s += ' WHERE ' + f' {r.choice(["AND", "OR"])} '.join(r.sample(conds, r.randint(1, 3)))
        if r.random() < 0.3:
            s += ' GROUP BY a, b HAVING count(*) > 1'
        if r.random() < 0.3:
            s += f' ORDER BY a {r.choice(["ASC", "DESC", ""])}, b'
        if r.random() < 0.2:
            s += ' LIMIT 10 OFFSET 5'
        return s

    stmts = [
        select,
        lambda: f'INSERT INTO t (a, b) VALUES (1, \'x\'), (2, \'y\')',
        lambda: f'UPDATE t SET a = a + 1, b = \'q\' WHERE {r.choice(conds)}',
        lambda: f'DELETE FROM t WHERE {r.choice(conds)}',
        lambda: 'CREATE TABLE t (id INTEGER PRIMARY KEY, name VARCHAR(20) NOT NULL, x numeric(10, 2))',
        lambda: f'WITH cte AS ({select()}) SELECT * FROM cte',
        lambda: 'CREATE FUNCTION f() RETURNS int AS $$ BEGIN RETURN 1; END; $$ LANGUAGE plpgsql',
        lambda: 'BEGIN; UPDATE a SET b = 1; COMMIT;',
        lambda: 'DECLARE x INT; BEGIN IF x > 1 THEN SELECT 1; ELSE SELECT 2; END IF; END',
        lambda: f'{select()} UNION ALL {select()}',
        lambda: 'ALTER TABLE t ADD COLUMN c text DEFAULT \'a;b\'',
        lambda: 'CREATE OR REPLACE VIEW v AS ' + select(),
        lambda: 'select * from foo where bar = 1 for update',
        lambda: 'INSERT INTO t SELECT * FROM u ON CONFLICT (id) DO NOTHING',
    ]
    out = []
    for _ in range(n):
        parts = [r.choice(stmts)() + r.choice(comments) for _ in range(r.randint(1, 3))]
        s = ';\n'.join(parts) + (';' if r.random() < 0.5 else '')
        if r.random() < 0.3:
            s = s.lower()
        if r.random() < 0.2:
            s = s.replace(' ', '\n  ', 2)
        out.append(s)
    return out


def main():
    repo = Path(sys.argv[1])
    corpus = sorted(set(from_tests(repo))) + generated(600, seed=11)
    Path(sys.argv[2]).write_text(json.dumps(corpus))
    print(len(corpus), 'statements')


if __name__ == '__main__':
    main()
