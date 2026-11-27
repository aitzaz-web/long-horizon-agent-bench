# Decisions made while building `tomlkit-spans` (unattended)

Each entry: what was decided and why. Spec decisions 1-10 from the request are
written into `instruction.md` as given; the entries below fill gaps in them or
cover setup.

## Source and environment

1. **Commit:** latest `master` at build time,
   `7bf7284dbd622557d9909f8fee017a4cb169a139` (2026-11-13, "Keep sorted TOML
   arrays in sync with serialized values (#644)"). tomlkit's default branch is
   `master`, not `main`.
2. **toml-test submodule vendored.** `tests/toml-test` is a git submodule and
   GitHub's archive omits it, so 680 conformance tests would have no data. The
   submodule commit pinned by that tomlkit commit
   (`08ed8697864548b3cdb4b8decbf496bef47e1c82`) is vendored as a second
   sha256-checked archive in both images.
3. **uv venv outside `/app`.** `UV_PROJECT_ENVIRONMENT=/opt/venv`, so `uv sync`
   works and the agent's repo (which is copied out as the artifact) stays
   small. `UV_OFFLINE=1`, `UV_FROZEN=1` as in sqlparse-lint.
4. **AGENTS.md commands offline:** `uv sync`, `uv run pytest`, `uv run mypy`
   and `python -m pytest tests` all work with the network off (verified).
   `pre-commit run --all-files` cannot work: pre-commit requires a git
   repository and the task deliberately ships none. Instead of faking a repo
   (which would break the no-history guarantee and the leak check), ruff
   0.17.4 (the version pre-commit pins) is installed so `ruff check` /
   `ruff format` work. tox (which drives poetry) is not supported.
5. **Pre-existing mypy/ruff findings left alone.** On the untouched repo,
   `uv run mypy` reports 33 errors (8 in tomlkit and its tests, 25 in the
   vendored `tests/toml-test/gen.py`), and ruff flags only `gen.py` (which
   upstream's pre-commit excludes). These are upstream state, not graded, and
   listed on the validity card.
6. **Same pins as sqlparse-lint:** base image digest, Claude Code 2.1.327,
   Codex 0.169.1, Node 22.23.4, uv 0.13.7; pytest 7.4.4 and PyYAML 6.0.3 from
   `uv.lock` for the system interpreter.

## Spec gaps filled

7. **Key spans for dotted keys are per part.** tomlkit stores `a.b.c = 1` as
   three nested keys, so each key object spans only its own part (the spec
   example `b` → `(1, 2, 1, 3)`); there is no single object for the whole dotted
   key in the document tree.
8. **"Last value" of a table** = the last value written in that table's own
   section (between its header and the next header), including dotted-key
   values; sub-tables defined by later headers are not part of the parent's
   span. A section with no values spans only its header. This reads "to the
   end of its last value" literally and keeps spans contiguous.
9. **Arrays of tables:** each entry follows the table rule; the AoT item itself
   spans from its first entry's start to its last entry's end (spec 1 says every
   parsed item has a span, and the AoT is an item).
10. **Implicit tables include dotted-key tables** (`a`, `b` in `a.b.c = 1`, also
    inside inline tables), not only header parents. No text "defines" them.
11. **Whitespace and comment items are `None`.** They are items produced by
    parsing, but spec 9 says comments and whitespace are not part of any span;
    giving them spans would contradict that.
12. **API snippet helpers are not "parsing".** `tomlkit.value()`,
    `tomlkit.array("[...]")` and `tomlkit.key_value()` run the parser
    internally; their results get `None`, because spec 1 assigns `None` to
    items "created through the API". "Produced by parsing" is defined as
    `parse()`, `loads()`, `load()`, `TOMLFile.read()`. (The first reference
    draft got this wrong; the m1 test caught it and the reference was fixed.)
13. **Out-of-order sections in `doc.body`:** the section that has its own
    header (`[a]`) is an ordinary table with a span; the part created by
    `[a.c]` is an implicit table (`None`). The spec states this with the
    example, since "every key and value keeps its own span" alone does not say
    what the section objects are.
14. **Booleans:** `doc["k"]` returns a plain `bool` for boolean values (existing
    tomlkit behavior), so the spec tells agents to use `.item("k")`; tests do.
15. **Copy semantics:** "copies keep them" covers `copy.copy`, `copy.deepcopy`,
    pickle, and the `.copy()` methods of tables, inline tables and documents.
    Arithmetic results (`+=`, `*`, `+ timedelta`) are "new" items → `None`.
    Assigning an already-parsed item object to another key is left unspecified
    and untested.
16. **`source_span` is read-only.** Tests accept AttributeError/TypeError on
    assignment but require the value to stay unchanged.
17. **Columns are Python `str` elements** (Unicode code points); an astral
    character such as 😀 is one column (not two UTF-16 units). Tabs are one
    column.

## Milestones and grading

18. **Regression group named `m7_regression`** to match the requested
    numbering (sqlparse-lint calls it `m0_regression`); the tooling treats any
    `m<digit>` key as a milestone group.
19. **Grader** is the sqlparse-lint grader with the package name and milestone
    list changed (generated by a script, no logic changes): only `tomlkit/` is
    copied into a pristine tree, a `pytest` regex scan plus a must-fail
    sentinel guard against tampering.
20. **Reference solution size:** 4 modified files (`parser.py`, `source.py`,
    `items.py`, `container.py`), +134/-8 lines, **no new files**, so the
    "mostly new files" warning does not apply. It is smaller than the 300-line
    guideline from step 2: the difficulty is in tomlkit's parser/container
    model rather than in volume. Recorded as a limitation on the card.

## Validity tooling changes (reusable)

21. **`validity/near_miss.py` gained `[[targeted]]` variants** (exact text
    edits of the reference, named `near_*`) and `edits` in `[[remove]]`
    entries, so hand-written near-misses (off-by-one columns, byte columns,
    CRLF as two breaks, trailing comments in spans, ...) can be specified per
    task. sqlparse-lint's config is unaffected.
22. **One surviving random mutant reviewed as equivalent**
    (`mutant_05_swap_and_or`, a defensive guard that is always true for parsed
    documents); see `validity.toml`.

## Tests corrected during authoring (not weakened)

23. `test_multiline_string_with_inner_quotes_at_end`: I mis-counted
    `""""x""""` as 10 characters; it is 9, so the expected end column is 13,
    not 14. The reference was right.
24. Two docstrings that quote the `"""..."""` spec sentence could not be raw
    triple-quoted strings; they were rewritten as escaped single-quoted
    strings with identical text (alignment still matches).

## Permissions (session)

25. At your request the project `.claude/settings.json` now allows all tools in
    bypass mode, keeping only `sudo` and `git push` denied (a deny refuses
    without prompting, so it cannot stall a run).
