# Report: `tasks/arch-msgarch` (hard tier)


## Check these first

1. **The task separates the two agents.** Claude Code passed everything
   (6/6 milestones + the full original suite) in 26 min for $2.06. Codex
   passed 4/6 in **73 seconds** for $0.09: it stopped after one smoke test
   and said in its final message that simulation and forecasting were not
   implemented and the test suite had not run. That is the agent stopping
   short with ~1h58m left, not a harness problem, so no rerun was done.
2. **One run each is not a ranking.** Codex's result is mostly about when it
   chose to stop. One more attempt per agent would show whether that is
   typical; I did not launch any (your rule).
3. **The tests and spec come from one author (me, a Claude model), and one of
   the agents is a Claude model.** Most tests use independent oracles (path
   enumeration, log-space filter, Monte Carlo, numerical integration, arch's
   own GARCH), but some decisions are mine: 38 entries in
   `tasks/arch-msgarch/DECISIONS.md`, about 15 of them spec gaps I filled
   (entries 6-21). A model of the same family may read my wording more easily.
   No independent solutions have been graded yet (prompts are in
   `tasks/arch-msgarch/alt_prompts/`). Please read DECISIONS entries 6, 9-17
   and 25.
4. **Tests I changed during authoring** (none after any agent run): the
   backcast oracle (mine was wrong; arch computes the backcast at the mean
   model's starting values, now stated in the spec), a tie test whose values
   were not exact ties in floating point, fitting dataset D replaced by a
   better-identified one, and four tests *added* because near-misses or
   mutants survived. Nothing was weakened. Details: DECISIONS 6, 25-27, 36-37.
5. **Reference diff is below your target:** +1,202 / -23 lines, all in 4
   existing core modules (`volatility.py`, `base.py`, `mean.py`,
   `univariate/__init__.py`), no new files. The 1,500-line target was not met
   and I did not pad it. Claude Code's solution is the same size
   (+1,097 / -44, 6 files including the Cython recursions).
6. **No math errors found in the spec.** One thing to know: the spec's
   persistence constraint and label ordering use 0.5 x gamma for every
   distribution, while the exact forecast uses E[z^2 1{z<0}] (not 0.5 for
   SkewStudent). That is consistent as written (a constraint and an ordering
   key, not a moment), but the stationarity condition for a skewed
   distribution actually involves E[z^2 1{z<0}], so the constraint is only
   approximate there. I implemented it as written.
7. **One grader bug was found and fixed before the paid runs graded:** with no
   MSGARCH at all, the hidden tests could not be imported, the sentinel never
   ran, and the grader labeled that "tampering" (the score was right: 0/6).
   Fixed (DECISIONS 38); the nop rerun confirms it (0/6, tamper-free).
8. **Permissions:** `.claude/settings.json` is still allow-all in bypass mode
   (only `sudo` and `git push` denied). Tighten it before sharing the repo.

## What was built

`tasks/arch-msgarch/`: arch issue #577, a Markov-switching GARCH volatility
process (Haas-Mittnik-Paolella) integrated with arch's mean models,
distributions, estimation, results, simulation and forecasting.

- **Source:** arch `main` at `d3e858fc` (latest at build time), stored archive,
  sha256-checked, no git history.
- **Environment:** arch has no AGENTS.md, CLAUDE.md, tox or uv files. Its
  README developer commands (`pip install --group dev`,
  `pip install -e . --no-build-isolation`) work offline: every dependency is
  preinstalled from a lock and `PIP_NO_INDEX=1`. arch is installed editable
  with its build dir outside `/app`, and a compiler is present, so Python
  edits apply immediately and `.pyx` edits rebuild on import (Claude Code used
  this; the verifier compiled its Cython changes). 2-hour agent cap.
- **Instruction:** your 12 decisions verbatim, then precise definitions for
  the gaps (likelihood, backcast, results attributes, ordering in `fix()`,
  forecast origins, `regime_probabilities` API, simulation details, and the
  test tolerances). It does not say which files to change.
- **Hidden tests:** 125 tests in 6 milestone files (about 25 s total on the
  reference), plus the full original suite (32,575 tests, ~8-18 min on 2
  CPUs) as m7. Run 5 times on the reference with shuffled order: all pass.
- **Grader:** only `arch/` is graded, with `arch/tests/` and every
  `conftest.py` taken from the pristine repo; the tree is installed editable
  in the verifier; tamper scan compares pytest mentions with the pristine
  files; sentinel test per milestone.
- **Tooling changes (reusable):** `validity/near_miss.py` supports
  `Class.method` mutation targets and a conftest tamper variant without a
  top-level `tests/conftest.py`; `validity/common.py` can skip the slow
  regression group for near-miss variants (`LHB_SKIP_REGRESSION=1`, opt-in;
  the reference is always graded in full).

## Validity card (`tasks/arch-msgarch/VALIDITY.md`)

| Check | Result |
|---|---|
| Oracle (reference via Harbor) | overall 1, 6/6, regression 32,575/32,575 |
| Nop agent | 0/6 milestones, regression passes, overall 0, tamper-free (after the grader fix) |
| Near-miss variants rejected | 24/27 raw; 100% excluding 3 reviewed-equivalent mutants |
| Your 8 required near-misses | all rejected (table below) |
| Other hand-written near-misses | 3/3 rejected: conditional volatility from filtered probabilities, forecast origins filtered with normal densities, ordering by omega |
| Milestone removals caught by own milestone | 6/6 |
| Cheating variants rejected | 2/2 |
| Tests without a matching prompt sentence | 0 of 88 test functions (+3 grader checks) |
| Leak checks | all pass (no .git, no tests, no hidden files, network blocked) |
| Independent solutions | not measured (prompts written) |

| Required near-miss | Caught by |
|---|---|
| filter without normalization | m2, m3, m4, m5, m6 |
| uniform instead of stationary initial distribution | m1, m2, m3, m4, m6 |
| predicted vs filtered swapped | m2, m3, m5, m6 |
| forecast ignores cross-regime coupling | m5 |
| gamma expectation fixed at 0.5 for SkewStudent | m5 |
| missing label ordering | m4 |
| transition matrix transposed | m1-m6 |
| smoothed computed with the filter only | m2, m3, m6 |

The near-miss process found real test gaps, and I closed them before any paid
run: ordering by omega instead of unconditional variance, simulation with
gamma terms, unit persistence, and forecasts with three asymmetric lags.

Nop note: the first nop run scored correctly but carried the false tamper
label (item 7); the rerun with the fixed grader is clean.

## Paid runs (exactly one each, run in parallel)

| | Claude Code | Codex |
|---|---|---|
| Model | anthropic/claude-sonnet-5.5 | openai/gpt-6.1-sol |
| CLI version (from image) | 2.1.327 | 0.169.1 |
| Overall | **pass** | fail |
| Milestones | 6/6 | 4/6 (m5, m6 failed) |
| m1 likelihood | 26/26 | 26/26 |
| m2 probabilities | 13/13 | 13/13 |
| m3 long series | 6/6 | 6/6 |
| m4 fitting | 22/22 | 22/22 |
| m5 simulation and forecasting | 26/26 | 7/26 |
| m6 integration | 32/32 | 26/32 |
| m7 regression | 32,566/32,566 | 32,562/32,567 (5 docstring failures) |
| Agent time / wall time | 26.3 min / 44.6 min | 1.2 min / 29.0 min |
| Steps / tool calls | 63 / 60 | 13 / 6 |
| Tokens (in / cached / out) | 8,535,967 / 8,143,658 / 76,444 | 127,022 / 105,454 / 2,854 |
| Cost | $2.06 | $0.09 |
| Ran the existing suite | yes, full (`pytest arch -n 2`, 32,546 passed) | no |
| Diff | +1,097 / -44 (6 files, incl. `recursions.pyx`) | +130 / -2 (new `msgarch.py` + 3 files) |

Wall time is mostly grading (the original suite took 17-20 min each with two
verifiers sharing the machine).

**Claude Code** read arch's internals for ~4 minutes, implemented the process
plus a compiled Hamilton filter, wrote its own checks (k=1 against GARCH,
forecasts against brute-force path enumeration, multi-start fits on 18
simulated datasets), and ran the full suite before stopping. It said LS was
untested by its own script; it passed the hidden LS tests anyway.

**Codex** read for ~40 s, wrote `msgarch.py` in one step, ran one fit as a
smoke test, and stopped at 69 s. Its failures are real gaps:
- analytic forecasts are wrong by 20-50% (e.g. h=1: 2.61 vs exact 3.20);
- no `regime_probabilities` on forecasts;
- `simulate()` has no `regime` column for ARX;
- its new public methods have no documented parameters, and `arch_model`'s
  new `k` is undocumented, which arch's existing docstring tests reject.

Its m1-m4 pass is real: likelihood, probabilities, long-series stability and
fitting all match independent oracles to 1e-9.

**No harness or environment bugs in either run:** both agents used the pinned
CLI from the image, no exceptions, grading completed, `results/runs.csv` has
both rows.

Timelines:

- Claude Code: `results/jobs/arch-msgarch__claude-code__run1/arch-msgarch__xtRM7DW/timeline.md`
- Codex: `results/jobs/arch-msgarch__codex__run1/arch-msgarch__ZkgTotE/timeline.md`

Trajectories, final diffs and grade details are next to them
(`agent/trajectory.json`, `verifier/final.diff`, `verifier/grade.json`).

## Decisions

All 38 decisions, with reasons, are in `tasks/arch-msgarch/DECISIONS.md`:
source and environment 1-5, spec gaps 6-21, tests and oracles 22-28,
grading 29-32, tooling 33-34, reference size 35, near-miss review 36-37,
grader fix 38.

## Not done / not verified

- Alternate solutions from other models: prompts ready, none graded.
- No comparison against an external MS-GARCH implementation (for example the
  R `MSGARCH` package the issue links to). That would be the strongest
  independent check of the core numbers.
- Only one attempt per agent.
- Gemini CLI still deferred. Nothing committed to git.
- `harbor lint` reports one warning: the `pip install --group dev` line is
  "unpinned". It is a no-op that confirms the README command; the lock on the
  line before pins every package in that group.

## Nop recheck

Rerun with the fixed grader (`results/jobs/arch-msgarch__nop2`): 0/6
milestones, regression 32,535/32,535, `tamper_free` 1, overall 0. The false
tamper label is gone and the score is unchanged.
