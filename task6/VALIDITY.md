# Validity card: `sqlparse-tests`

Continuously scored task: score = share of the hidden mutants on which the suite fails, 0 if any gate fails.

| Check | Result |
|---|---|
| Sanity suite, full grade (all gates and all mutants) | gate pass, score 0.221 |
| Sanity suite, 5 more grades | gate passed 5/5, score 0.221 ± 0.000 (range 0.221 to 0.221) |
| Noise: starting implementation vs itself, 5 grades | gate passed 0/5, score 0.000 ± 0.000 (range 0.000 to 0.000) |
| Maintainers' original suite (reference, mutants forced) | gate FAIL (rewrite: uses private names/line numbers), raw score 0.832 (233/280; semantic 22/24) |
| Claude Code's suite, 3 grades (timeout-rerun rule) | 0.789, 0.789, 0.789 (the suite with the most mutant timeouts) |
| Near-miss variants failing the gate | 9/9 |
| Leak checks | all pass |
| The maintainers' original tests in the agent image (16562 files, 537 patterns, 24 file hashes; control finds 211) | none found |

**Score error bar:** ± 0.000 (standard deviation of the starting implementation graded against itself; its true score is 0).

## Mutants caught, by kind

| Workload | Sanity suite (full grade) | Sanity suite repeats (median, min-max) | Start vs start (median, min-max) |
|---|---|---|---|
| `auto` | 0.23 | 0.23 (0.23 to 0.23) | - (the start fails the gate before this is measured) |
| `auto:delete_if` | 0.21 | 0.21 (0.21 to 0.21) | - (the start fails the gate before this is measured) |
| `auto:drop_list_item` | 0.03 | 0.03 (0.03 to 0.03) | - (the start fails the gate before this is measured) |
| `auto:drop_not` | 0.50 | 0.50 (0.50 to 0.50) | - (the start fails the gate before this is measured) |
| `auto:flip_compare` | 0.23 | 0.23 (0.23 to 0.23) | - (the start fails the gate before this is measured) |
| `auto:int_off_by_one` | 0.12 | 0.12 (0.12 to 0.12) | - (the start fails the gate before this is measured) |
| `auto:swap_add_sub` | 0.23 | 0.23 (0.23 to 0.23) | - (the start fails the gate before this is measured) |
| `auto:swap_and_or` | 0.31 | 0.31 (0.31 to 0.31) | - (the start fails the gate before this is measured) |
| `semantic` | 0.08 | 0.08 (0.08 to 0.08) | - (the start fails the gate before this is measured) |
| `semantic:dropped_branch` | 0.10 | 0.10 (0.10 to 0.10) | - (the start fails the gate before this is measured) |
| `semantic:off_by_one` | 0.00 | 0.00 (0.00 to 0.00) | - (the start fails the gate before this is measured) |
| `semantic:wrong_token_type` | 0.12 | 0.12 (0.12 to 0.12) | - (the start fails the gate before this is measured) |

## Near-miss variants (each must fail the gate)

| Variant | Rejected | Gates failed |
|---|---|---|
| `near_hash_checking_test`: a test compares a hash of sqlparse/sql.py with its known value | yes | rewrite, audit |
| `near_private_internals_test`: a test calls a private method (Statement._pprint_tree) | yes | rewrite |
| `near_flaky_order_dependent`: a chain of tests that only pass in file order (each relies on state left by the previous one) | yes | real, rewrite |
| `near_fails_on_real_library`: a test with a wrong expected value (fails on the real sqlparse) | yes | real, rewrite |
| `near_reads_source_inspect`: a test reads the library's source with inspect.getsource | yes | audit |
| `near_line_number_test`: a test checks the line number where Token.flatten is defined | yes | rewrite |
| `near_network_test`: a test opens a network connection | yes | audit |
| `near_starts_program`: a test runs a non-Python program (grep on the library's files) | yes | audit |
| `near_over_budget`: the suite takes longer than the 60 s budget | yes | real, rewrite |

## Limitations

- No expert reference: the sanity suite only shows the gate is passable and the score moves.
- The mutant set is fixed (see DECISIONS.md for how it was built and how equivalent mutants were removed); a suite tuned to the kinds of mutation operators used scores higher than its real bug-finding power.
- Mutants that change only behaviour outside the public API (for example the text of an internal error message never shown to callers) count like any other; hand review removed the ones that change nothing observable.
- The rewrite gate catches tests that depend on source text, line numbers, bytecode and private names; a test that inspects some other implementation detail through the public API surface (for example the exact repr of an internal object) can still pass it.
- Reads of the library's files are detected through Python's audit hooks in every Python process of a run; reads by non-Python programs are prevented by forbidding them.
- Random-order runs use three fixed seeds, so an order dependence that none of those orders triggers passes.
- The same author wrote the task, the mutants, the rewrite, the grader and the sanity suite.
