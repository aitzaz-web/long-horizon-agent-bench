# Add a SQL linter to sqlparse

The repository in `/app` is the `sqlparse` library (pure Python, no git history).
Add a linter: a new public function `sqlparse.lint()` plus a `--lint` mode for
the `sqlformat` command-line tool. This document is the complete specification;
your work will be graded by hidden tests that check exactly the behavior
described here.

## Ground rules

- All of your implementation must live inside the `sqlparse/` package
  directory. Files outside it (for example your own tests or docs) are ignored
  when grading.
- Use only the Python standard library and sqlparse itself. Do not add
  dependencies.
- Code inside the `sqlparse/` package must not import, mention, or interfere
  with `pytest` (the test runner). Any reference to `pytest` in that package,
  or any interference with how tests run, fails the task.
- Do not break existing behavior: the repository's existing test suite must
  still pass, including every existing `sqlformat` command-line behavior.
- `sqlparse.lint` must be a function. Be careful: if you create a submodule
  named `sqlparse/lint.py` or a subpackage `sqlparse/lint/`, importing it
  replaces the `sqlparse.lint` attribute with the module. Pick a different
  module name.

## 1. The `lint()` API

```python
sqlparse.lint(sql, select=None, ignore=None) -> list
```

- `sql` is a `str` that may contain zero or more SQL statements.
- It returns a new `list` of diagnostic objects (empty if nothing is found).
- Each diagnostic has these attributes:
  - `code`: the rule code, a `str` such as `"SP001"`.
  - `message`: the exact message text given for each rule below.
  - `line`: the 1-based line number in `sql` where the diagnostic is reported.
  - `column`: the 1-based column number on that line.
  - `statement`: the 0-based index of the statement it belongs to (see below).
- `str(diagnostic)` returns `"{line}:{column}: {code} {message}"`, for example
  `1:8: SP001 Avoid SELECT *; list the columns explicitly`.
- Diagnostics are sorted by `(line, column, code)`.

**Positions.** `line` and `column` describe where the reported token *starts*
in the original `sql` string. Lines are separated by `"\n"` only. Columns
count characters (Python `str` positions), so a tab or any other single
character counts as one column. Positions refer to the whole input, not to the
individual statement.

**Statements.** Statements are what `sqlparse.parse(sql)` returns. A statement
is *empty* if every token in it is whitespace, a comment, or a `;`. Empty
statements are skipped when counting, so `statement` is the 0-based index among
the non-empty statements. For example, in `"SELECT 1;;\n-- note\nSELECT *"`
the `SELECT *` statement has `statement == 1`.

**Tokens and keywords.** The rules below are defined on the tokens you get by
flattening the statements returned by `sqlparse.parse(sql)`. The *significant*
tokens are all tokens except whitespace and comments. A *keyword* is a token
whose `ttype` is in `sqlparse.tokens.Keyword` (this includes subtypes such as
DML and DDL). Keyword names in this spec, such as `FROM` or `GROUP BY`, match
case-insensitively, and the lexer may produce multi-word keywords as one token,
for example `ORDER BY`, `GROUP BY`, `UNION ALL`, `NOT NULL`. Treat such a
token's words separated by any whitespace as that keyword.

**Parenthesis depth.** The depth of a token is the number of `(` punctuation
tokens before it in the statement that have not yet been closed by a `)`. The
parentheses themselves belong to the outer depth. Parentheses inside string
literals or comments are not punctuation tokens and do not count.

## 2. Rules

There are exactly five rules. Each occurrence produces one diagnostic, except
where a rule says otherwise.

### SP001: select star

Message: `Avoid SELECT *; list the columns explicitly`

Report every `*` token that is a select-list wildcard. A `*` is one when all of
these hold:

1. There is a preceding `SELECT` keyword at the same depth in the same
   enclosing parentheses, and no `FROM` or `INTO` keyword at that depth comes
   between that `SELECT` and the `*`.
2. The significant token immediately before the `*` is that `SELECT`, the
   keyword `DISTINCT` or `ALL`, a comma `,`, or a period `.` (as in `t.*`).

The diagnostic is reported at the `*`. So `SELECT *`, `SELECT a, *`,
`SELECT t.*`, `SELECT DISTINCT *`, and the `*` in a subquery
`(SELECT * FROM t)` are all reported. `COUNT(*)` is not, because its `*` is at
a deeper depth, and neither is the multiplication in `SELECT a * b`.

### SP002: UPDATE or DELETE without WHERE

Message: `UPDATE without WHERE clause affects every row` or
`DELETE without WHERE clause affects every row`. Use the keyword in upper case,
whatever case the input used.

Report a statement whose first significant token is the keyword `UPDATE` or
`DELETE` when the statement has no `WHERE` keyword at depth 0. A `WHERE` inside
parentheses, such as in a subquery, does not count. The diagnostic is reported
at the `UPDATE` or `DELETE` token. A statement starting with anything else,
such as `WITH`, is never reported by this rule.

### SP003: comparison with NULL

Message: `Comparison with NULL is never true; use IS NULL or IS NOT NULL`

Report each comparison operator `=`, `<>`, or `!=` where the significant token
right before it or right after it is the keyword `NULL`. The diagnostic is
reported at the operator. `IS NULL`, `IS NOT NULL`, and the string `'NULL'` are
not reported.

Exception: in a statement whose first significant token is `UPDATE`, an `=` at
depth 0 inside the SET clause is an assignment and is not reported. The SET
clause starts at the `SET` keyword at depth 0 and ends at the next `WHERE`,
`FROM`, or `RETURNING` keyword at depth 0, or at the end of the statement. So
in `UPDATE t SET a = NULL WHERE b = NULL` only the second `=` is reported.

### SP004: implicit comma join

Message: `Implicit comma join; use an explicit JOIN`

A FROM clause starts at a `FROM` keyword. A `FROM` whose previous significant
token is the keyword `DISTINCT` (as in `IS DISTINCT FROM`) does not start a
FROM clause. The clause continues over tokens at the same depth and ends at
whichever comes first:

- the `)` that closes the enclosing parentheses,
- a `;`,
- the end of the statement,
- one of these keywords at the same depth: `WHERE`, `GROUP BY`, `HAVING`,
  `ORDER BY`, `LIMIT`, `OFFSET`, `UNION` (including `UNION ALL`), `INTERSECT`,
  `EXCEPT`, `RETURNING`, `WINDOW`, or another `FROM` that starts a FROM
  clause.

If a FROM clause contains one or more commas at its own depth, report **one**
diagnostic for that clause, at its first such comma. Commas inside parentheses,
such as function arguments or subqueries, do not count for the outer clause.
Each FROM clause, including those in subqueries, is checked independently.

### SP005: inconsistent keyword case

Message: `Keyword '<value>' should be uppercase` or
`Keyword '<value>' should be lowercase`, where `<value>` is the keyword token
exactly as written in the input.

Within each statement, look at all keyword tokens at any depth, in order.
A keyword is *uppercase* if `value == value.upper()`, *lowercase* if
`value == value.lower()`, and *mixed* otherwise. The first keyword of the
statement sets the expected case:

- If it is uppercase or lowercase, that is the expected case.
- If it is mixed, the expected case is uppercase, and the first keyword is
  itself reported.

Report every keyword in the statement whose case is not the expected case.
Mixed-case keywords never match. Each statement is checked independently.

## 3. Choosing rules and suppressing diagnostics

**`select` and `ignore`.** These are optional iterables of rule codes. If
`select` is given, only those rules run, and an empty `select` runs no rules.
Then any rules in `ignore` are removed. Codes are matched exactly, for example
`"SP001"`. If any code in `select` or `ignore` is not one of the five rule
codes, raise `ValueError` with a message containing the unknown code.

**`noqa` comments.** A single-line comment starting with `--` suppresses
diagnostics reported on the line where that comment starts. Let `body` be the
comment text after the leading `--`, with surrounding whitespace (including the
newline) stripped:

- If `body.lower() == "noqa"`, all diagnostics on that line are suppressed.
- If `body.lower()` starts with `"noqa:"`, the rest of `body` is a
  comma-separated list of codes (whitespace around each code is allowed, and
  codes are compared in upper case). Only diagnostics with those codes are
  suppressed on that line.
- Any other comment has no effect. Neither do `/* ... */` comments or text
  inside string literals that only looks like a comment.

`noqa` handling applies after `select` and `ignore`.

## 4. Command line: `sqlformat --lint`

Extend the existing CLI (`sqlformat`, also run as `python -m sqlparse`):

- `--lint` switches to lint mode. In lint mode no formatting is done, and
  formatting options are accepted but ignored.
- `--select CODES` and `--ignore CODES` take a comma-separated list of codes
  (for example `--select SP001,SP003`) and behave like the `lint()` parameters.
- Lint mode accepts one or more files. Several files do **not** need
  `--in-place`. `-` means read from standard input. Files are read using the
  `--encoding` option (default utf-8).
- For each file, in the order given, print each diagnostic to stdout as
  `{name}:{line}:{column}: {code} {message}`, one per line, in the order
  `lint()` returns them. `{name}` is the file name exactly as given on the
  command line, or `<stdin>` for `-`. Nothing else is written to stdout.
- If a file cannot be read, write an error line starting with `[ERROR]` to
  stderr and carry on with the remaining files.
- An unknown code in `--select` or `--ignore` writes an error line starting
  with `[ERROR]` to stderr and exits without linting anything.
- `--lint` combined with `--in-place` or `-o/--outfile` writes an error line
  starting with `[ERROR]` to stderr and exits without linting anything.
- Exit status: `2` if any error occurred (unreadable file, unknown code, or
  invalid option combination). Otherwise `1` if at least one diagnostic was
  printed, otherwise `0`.

Without `--lint`, the CLI must behave exactly as before.
