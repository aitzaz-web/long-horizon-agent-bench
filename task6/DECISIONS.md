# Decisions made while building `sqlparse-tests` (task6, unattended)

1. **Pinned commit.** sqlparse 09dbe1e (the same commit as sqlparse-lint),
   GitHub archive, sha256-checked. The agent's tarball was rebuilt on the host
   **without `tests/`** (31 members removed) and vendored with its own sha256,
   so no layer of the agent image ever contained the original tests (removing
   them in a RUN step would leave them in the COPY layer). Plain pip install
   (`--no-cache-dir`); none of sqlparse-lint's uv caches, which could hold
   project files. pytest 8.4.1, pytest-randomly 3.16.0, hypothesis 6.170.17.
2. **Leak checks**: `validity/source_leak_check.py` scans every file of the
   agent image (plus gzip contents and zip/wheel/tar members) for the
   sha256 of every original test file and for distinctive lines from them.
3. **Public API** = what the docs describe: parse, parsestream, format and
   its options, split, sqlparse.sql classes and public methods,
   sqlparse.tokens, the Lexer extension points, sqlparse.exceptions, the
   sqlformat CLI.
4. **The equivalent rewrite** (`build/rewrite.py`, verified):
   - 82 private names (leading `_`) and internal helpers renamed. Excluded:
     names that are also string literals (getattr use), helper names that are
     also attributes of other objects (`group` as in `match.group()`), and
     names built by string dispatch (`'_process_' + name`), 16 in all.
   - Runs of undecorated functions and methods reversed.
   - An unused local added to every function, so all bytecode changes.
   - Everything regenerated with ast.unparse, which drops comments and moves
     every line.

   Verified by a behavioural fingerprint over 1,110 SQL statements: the token
   tree, str round trip, split, parsestream, the lexer stream, every public
   group method, and 20 format option sets. It was byte-identical to the
   original. Of the maintainers' 537 passing tests, 24 fail on the rewrite,
   all of them private-internal uses (`Lexer._SQL_REGEX`,
   `Statement._pprint_tree`, the internal utils helpers). **The maintainers'
   own suite therefore fails this task's rewrite gate**; it is still scored
   against the mutants as the human reference, as the spec asks.
5. **Mutants**: 300 automated mutants over every module (the repo's AST
   operators: flip_compare, swap_and_or, drop_not, int_off_by_one,
   drop_list_item, delete_if, swap_add_sub; sampled round-robin by operator
   with seed 6), plus 25 hand-written semantic mutants
   (`build/semantic_mutants.py`). There are 7 off-by-one, 8 wrong token type
   and 10 dropped edge-case branch mutants.
6. **Removing equivalent mutants** (record: `build/review/mutant_review.json`).
   Every candidate was run three ways: a smoke test, the fingerprint, and the
   maintainers' suite.
   - 25 were stillborn (import or a trivial parse fails) and were removed,
     since any test catches them.
   - 210 changed the fingerprint and are definitely live.
   - 55 changed neither the fingerprint nor the maintainers' results; I
     reviewed each diff by hand.
   - The 35 caught only by the maintainers' suite were reviewed too, because
     that suite tests private internals.

   Removed:
   - **6 equivalent or unreachable**:
     - a001: whitespace skip in matching groups
     - a177: 'ORDER BY' split word; the regex 'OR' already matches it
     - a222: a depth only compared with 0
     - a251 and **s05** (one of my own semantic mutants): changes to the
       splitter's parenthesis level, an attribute that is written and never
       read
     - a092: a None branch no caller can reach
   - **14 not observable through the public API**: 8 change `__all__` of
     the internal filters/engine modules, and 6 change the private
     `_pprint_tree`.

   Kept as live, including mutants neither the corpus nor the maintainers
   catch: for example, right_margin (the fingerprint had no right_margin
   option), CLI options, block handling in the splitter, the deprecated
   `re.TEMPLATE` flag (it warns), `__all__` of the top-level package
   (observable via `import *`), and hex literals.
   **Final set: 280 mutants (256 automated, 24 semantic).**
7. **Running a suite**:
   - Only `tests/` is used, against a fresh copy of a library, from a fresh
     working directory, with an empty pytest.ini.
   - The library sits at a new random path every run, so a test that keys
     on the library's path fails the real runs.
   - Hypothesis has a fixed seed (`--hypothesis-seed=0`) and a fresh
     database per run.
   - Real runs use pytest-randomly with three fixed seeds that the agent is
     not told.
   - Mutant runs are in file order with `-x`. A timeout of max(10 s, 3x the
     slowest real run) counts as caught.
8. **Audit**: a `sitecustomize` audit hook is on PYTHONPATH, so it is in
   every Python process of a run, including ones the tests start. It flags:
   - opening any file under the library directory, except by the import
     system or Python's warning formatter
   - socket connect, bind, getaddrinfo and sendto
   - starting any program that is not Python
9. **Time budget**: 60 s per real-library run on one CPU (stated to the
   agent). The verifier timeout is 3 h, enough for 280 mutant runs at that
   budget on 2 CPUs.
10. **Score noise**: the score is deterministic (fixed seeds and orders);
    only timeouts can vary. The card reports 5 repeat gradings of the sanity
    suite. The starting state (no tests/) always fails the gate with a score
    of 0, so "start graded 5 times" carries no information here; it is still
    run for the card.
11. **No expert reference** (as requested). Sanity solution: 21 public-API
    tests in one file.
12. **Agent time limit 2 hours** (spec), medium reasoning effort.
13. **Fix after the first validity pass: timed-out mutant runs are retried
    once.** In one of six gradings of the sanity suite, 13 mutants that
    normally finish in under a second hit the 10 s timeout. The machine
    stalled while leak scans and task7's suite ran alongside, so the score
    moved from 0.221 to 0.268. A timed-out mutant run is now repeated, and
    counts as caught only if it fails or times out again. Genuinely hanging
    mutants still count.
14. **Leak-check false positives fixed.** The generic name check matched the
    rewritten library's file names (`utils.py`, `exceptions.py`), which occur
    everywhere; the rewrite is a transform of the public library, so it is
    marked public. The hidden mutants stay checked. The file-hash scan
    matched empty files (dpkg lock files against the empty
    `tests/__init__.py`), so files under 64 bytes are no longer hashed.
    Their contents are still checked line by line.
15. **Audit false positive fixed (gate attempt 2).** pytest reads the
    library's source when it renders the report of a failed or **xfailed**
    test. That happens on passing runs too: the maintainers' suite has 2
    xfail tests and was flagged for reading `__init__.py`, `filter_stack.py`
    and `right_margin.py`. Any agent suite using `xfail` would have failed
    the gate. Reads made inside pytest's traceback rendering
    (`_pytest/_code/code.py: repr_traceback_entry`) are now allowed. Direct
    `open`, `inspect.getsource`, linecache and hashing stay flagged, and the
    rewrite gate independently rejects tests that depend on source text.
16. **A near-miss of mine was broken**: the hash-checking test had a syntax
    error (a `\\` line continuation inside a TOML literal string), so it was
    rejected for the wrong reason. Fixed, and every near-miss test file is
    now compiled before grading. It now passes the real-library runs and is
    rejected by the rewrite gate and the audit, as intended.
17. **Source-leak scan: public lines excluded.** 5 of 542 line patterns also
    occur in the public repository (documentation and benchmark snippets
    such as `from sqlparse.lexer import Lexer`), so they are not leaks and
    are dropped. 537 line patterns and 24 file hashes remain; none was found
    in the agent image.
18. **Grader fix after the runs: the library copy lives under `site-packages`.**
    Gemini's suite failed the audit gate in-run. The stack of every flagged
    read pointed into Hypothesis (`_hypothesis_pytestplugin` →
    `_get_local_constants` → `constants_from_module`), not into the agent's
    tests. Hypothesis 6.x reads the source of every imported module it
    considers local to mine constants, and anything outside `site-packages`
    counts as local. That tripped the audit for any suite using Hypothesis,
    which the instructions offered. It also made generated inputs depend on
    each mutant's source text. The library copy now sits at
    `/tmp/lib-<random>/site-packages/sqlparse`, as in a real install, so
    Hypothesis treats it as third-party; the audit is unchanged. This was a
    harness problem, not the agent's, so all three task6 runs were regraded
    with the fixed grader (official results in `results/regrades/`); the
    agents were not rerun, since their suites are unaffected. task6's
    validity checks were rerun with the fixed grader.
19. **Grader fix after the runs: load-induced timeouts no longer count as
    catches.** The regrade for entry 18 showed in-run scores of 1.000
    (Codex) and 0.989 (Claude) falling to 0.911 and 0.825. Every difference
    was a mutant that timed out in-run (45 and 132 timeouts) but passed in
    about 10 s on the quiet machine. Real runs are timed one at a time on
    one CPU; mutants run in parallel on all CPUs with a limit of 3x the
    slowest real run. With six agents sharing the machine, a suite that
    passes took longer than that, and the existing same-limit retry did not
    help. Even on the quiet machine some survivors finished at 93% of the
    limit, so the score depended on load. Now a mutant that times out is
    rerun once with a limit of max(60 s, 10x slowest real run) and counts as
    caught only if it fails or times out again (a real hang). This only
    removes false catches; no gate changed. instruction.md now says so (the
    agents saw the previous text, which described only the 3x limit). All
    three runs and the validity checks were regraded again with this grader.
    **Effect, and a judgment call to check.** With the rerun rule, the
    quiet-machine scores are Codex 0.871, Claude 0.789, Gemini 0.807 (Gemini's
    suite runs in under 1 s, so no mutant of its run timed out). The quiet
    regrade under the old 3x rule gave 0.911, 0.825 and 0.807. The difference
    is not only load: 10-12 mutants per suite make sqlparse 2-9x slower with no
    change in output. Under the 3x rule a long suite "catches" them by timeout
    without any test checking anything, and even on a quiet machine some
    survivors sat at 93% of the limit. The rerun rule counts only real hangs
    (2 per suite, still running at 60 s). Claude and Gemini swap places
    between the two rules (0.825 vs 0.807 under 3x; 0.789 vs 0.807 now).
    REPORT.md shows both numbers. Official = the rerun rule, since it is the
    one whose result does not depend on machine speed.
