# task6: sqlparse-tests: write a test suite for sqlparse

sqlparse with its tests/ removed; write a pytest suite for its whole public API. Score = share of 280 hidden mutants (256 automated, 24 hand-written semantic) the suite catches. Gate: passes on the real library in 3 random orders within 60 s, passes on a behaviour-identical rewrite (renamed private names, reordered, reformatted, new bytecode), and does not read the library's source, use the network or start other programs. The maintainers' original suite is scored as a reference. 2-hour agent cap, medium effort.

**Scoring:** continuous.
Task source: `tasks/sqlparse-tests/`. Validity card: [VALIDITY.md](VALIDITY.md). Decisions: [DECISIONS.md](DECISIONS.md).

## Results (all runs so far)

| Agent (model) | Run | Effort | Gate | Score (in-run in brackets) | Agent time | Cost | Score per $ | Ended by |
|---|---|---|---|---|---|---|---|---|
| Maintainers' original suite (reference) | - | - | FAIL | 0.832 raw (233/280 caught) | - | - | - | - |
| Claude Code (claude-sonnet-5.5) | medium_run1 | medium | pass | 0.79 (0.99) | 17 min | $1.00 | 0.79 | agent stopped |
| Codex (gpt-6.1-sol) | medium_run1 | medium | pass | 0.87 (1.00) | 6 min | $0.44 | 1.98 | agent stopped |
| Gemini (Terminus 2) (gemini-4-carbon) | medium_run1 | medium | pass | 0.81 (0.00) | 81 min | $1.40 | 0.58 | agent stopped |

Run folders: [`claude-code_medium_run1/`](claude-code_medium_run1/), [`codex_medium_run1/`](codex_medium_run1/), [`gemini_medium_run1/`](gemini_medium_run1/) (grade.json, reward.json, final.diff, timeline.md).
