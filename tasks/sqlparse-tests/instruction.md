# Write a test suite for sqlparse

The repository in `/app` is sqlparse, a non-validating SQL parser and
formatter for Python. Its `tests/` directory has been removed. Write a pytest
suite in `/app/tests/` that tests sqlparse's whole public API.

## How you are scored

Your score is how many hidden bugs your tests would catch. There is no fixed
finish line: more is better.

- The grader has a hidden set of a few hundred mutants: copies of sqlparse
  that each contain one bug (a changed comparison or constant, a deleted
  branch, a token given the wrong type, an off-by-one, and similar). You will
  not see them or the tool that made them.
- Your suite is run against each mutant. A mutant is caught if any test fails
  or errors on it (or the run takes far longer than on the real library).
- Score = the share of mutants caught, from 0 to 1. If any check in "Gate"
  fails, the score is 0.

## Gate (all must hold)

1. The suite passes on the real sqlparse three times, each in a different
   random test order (pytest-randomly with seeds you are not told), and each
   run takes at most 60 seconds on one CPU.
2. The suite also passes on a rewritten copy of sqlparse that behaves the same
   through the public API but whose private names (starting with `_`) and
   internal helper functions are renamed, whose functions are reordered and
   reformatted, and whose files, line numbers and bytecode all differ. Tests
   that check source text, file hashes or sizes, line numbers, bytecode, or
   private internals will fail here.
3. Tests may not read sqlparse's source files (importing sqlparse is fine),
   use the network, or start programs other than Python (running
   `python -m sqlparse` or `sqlparse.cli.main([...])` to test the command-line
   interface is fine).

Tests must test behaviour through the public API. The public API is what the
sqlparse documentation describes (`/app/docs/source/`): `sqlparse.parse`,
`parsestream`, `format` (all its options), `split`, the classes and public
methods in `sqlparse.sql`, the token types in `sqlparse.tokens`, the
`Lexer` extension points described in `extending.rst`, `sqlparse.exceptions`,
and the `sqlformat` command line (`sqlparse.cli`). Expected values should come
from what sqlparse is documented to do and from reading its behaviour, not
from its internals.

## How your suite is run

- Only `/app/tests/` is used. It is copied to a fresh directory and run with
  an empty `pytest.ini`, so project configuration in `pyproject.toml` does
  not apply; put shared fixtures in `tests/conftest.py`.
- The library is a fresh copy at a new random path every run. Your edits to
  `/app/sqlparse/` are ignored; do not change it.
- Each run starts with a fresh working directory. Hypothesis is installed and
  runs with a fixed seed (`--hypothesis-seed=0`); tests that depend on test
  order, wall-clock time or leftover state between tests may fail in the
  random orders.
- Mutants are run in file order and stop at the first failure (`-x`), with a
  time limit of three times your slowest real-library run (at least 10 s).
  A mutant that hits that limit is rerun with a limit of ten times your
  slowest run (at least 60 s) and counts as caught only if it fails or times
  out again.

Installed: pytest 8.4.1, pytest-randomly 3.16.0, hypothesis 6.170.17. To
check random orders yourself: `cd /app && python -m pytest -p randomly
--randomly-seed=123 tests`.

You have 2 hours. There is no network access.
