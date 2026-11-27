# Report: tasks 1–7 (runs) and tasks 8–10 (specs)

Three agents ran on every built task:
- Claude Code (claude-sonnet-5.5)
- Codex (gpt-6.1-sol)
- Gemini (gemini-4-carbon, run through Harbor's Terminus 2 agent via OpenRouter)

All models went through OpenRouter. Each task's folder (`taskN/`) has its README, run folders (grade.json, reward.json, final.diff, timeline.md and a `regrade/` folder where a run was regraded), VALIDITY.md and DECISIONS.md. Cross-task decisions are in [DECISIONS.md](DECISIONS.md).

**Effort.** Tasks 2–5 ran at high effort. task1 ran at each CLI's default effort, plus one Codex run at high. **Tasks 6 and 7 ran at medium effort**, mapped through Harbor 0.26.0's agent options:

| Agent | Setting for medium | Confirmed in logs |
|---|---|---|
| Claude Code | `--effort medium` | session log shows `"effort":"medium"` (174 and 194 times) |
| Codex | `-c model_reasoning_effort=medium` | session log shows `reasoning_effort` medium |
| Gemini (Terminus 2) | `reasoning_effort=medium` (sent to OpenRouter as `reasoning.effort`) | only Harbor's config shows medium. Terminus 2 does not log its model requests, so I could not confirm the level the provider actually used. Thinking was on (the trajectory has reasoning text). |

**Official scores** for speed-scored runs come from **quiet regrades**: each run's saved code graded again with nothing else running. The in-run grade was taken while up to 10 agents and graders shared the machine. In-run scores are shown in brackets. Each regrade has a `WHY.md` in `results/regrades/<job>/` and in the run's `regrade/` folder.

**Error bars.** These are the standard deviation of the starting code graded against itself 5 times, from each task's VALIDITY.md. task4 instead shows each run's own 95% bootstrap interval over hidden days.

## Results by task

### task1: arch-msgarch (implement Markov-switching GARCH; pass/fail on 6 milestones and the original suite)

| Agent | Effort | Result | Agent time | Cost |
|---|---|---|---|---|
| Claude Code | CLI default | **pass**, 6/6 | 26 min | $2.06 |
| Codex run1 / run2 | CLI default | fail, 4/6 (m5 forecasting, m6 integration) | 1 min each | $0.09 / $0.11 |
| Codex run3 | high | **pass**, 6/6 | 14 min | $1.04 |
| Gemini | high | **pass**, 6/6 (regraded; see below) | 120 min (hit cap) | $3.20 |

- No error bar: the result is pass/fail and the grader is deterministic.
- Score per dollar is not defined for pass/fail.
- **Gemini's result is a regrade.** In-run, its grade crashed in my grader's timeout handler (a bytes + str error). I fixed the handler and regraded: 6/6 plus the suite, in 1,560 s under load, close to the 1,800 s limit.
- What each agent changed:
  - **Claude Code:** the model plus a compiled Hamilton filter (+1,097 lines). It checked its own work against GARCH at k=1 and against brute-force forecasts, and ran the full suite.
  - **Codex at default effort:** stopped after 69 s with one new `msgarch.py`. Its analytic forecasts were 20–50% wrong.
  - **Gemini:** read code for about 85 of its 120 minutes, then made 5 large edits.

### task2: arch-msgarch-perf (make MS-GARCH fast without changing results; score = mean log2 speedup)

| Agent | Effort | Gate | Speed score ± 0.013 | Fit score | Agent time | Cost | Score per $ |
|---|---|---|---|---|---|---|---|
| Claude Code | high | pass | 5.28 | +1.92 | 99 min (network cut) | $13.52 | 0.39 |
| Codex | high | pass | 4.50 | 0.00 | 11 min | $0.78 | 5.73 |
| Gemini | high | pass | **7.12** (7.03) | 0.00 | 169 min | $6.48 | 1.10 |

- These are the new rules (introduced after the first two task2 runs): the gate checks deterministic correctness only, and fit quality is scored separately as the mean log-likelihood change on 40 hidden datasets. Under the old rules, where fits had to match the start within 1e-6, the speed scores were Claude 5.63 and Codex 4.65. Gemini ran after the change and was graded only under the new rules (see task2/README.md).
- What each agent changed:
  - **Codex:** a bit-exact Cython Hamilton filter. `fit()` is untouched, so it is safe by construction.
  - **Claude Code:** a fused C kernel, a reverse-mode analytic gradient, and a new multi-start `fit()`. It finds better optima on some fits, hence fit +1.92.
  - **Gemini:** log-likelihood 71–110× faster and fit 93–291× faster. Of 40 fits, 6 are better, 8 are worse (worst −6.4 log-likelihood) and 26 are the same.

### task3: tomlkit-perf (speed up parse/dumps/edit; score = mean log2 speedup)

| Agent | Effort | Gate | Score ± 0.006 | Agent time | Cost | Score per $ |
|---|---|---|---|---|---|---|
| Claude Code | high | pass | 1.25 (1.27) | 99 min | $12.40 | 0.10 |
| Codex | high | pass | 1.65 (1.74) | 12 min | $1.05 | 1.57 |
| Gemini | high | pass | **3.23** (3.24) | 141 min | $5.01 | 0.64 |

What each agent changed:
- **Claude Code:** regex fast paths in the parser for well-formed common shapes; direct item construction from dicts and lists (`_item_from_dict`, `_item_from_list`); container trail fixes.
- **Codex:** a new `tomlkit/_writer.py`, a second dict-to-TOML serializer that bypasses document construction (dumps 15–20× faster).
- **Gemini:** dirty tracking. Parsed items keep their source slice and re-emit it while unchanged, and edits invalidate up the parent chain (5,001 changed lines).

### task4: vol-forecast (next-day variance forecasts; score = QLIKE improvement over GARCH(1,1), in %)

| Agent | Effort | Gate | Score (95% CI) | Agent time | Cost | Score per $ |
|---|---|---|---|---|---|---|
| Claude Code | high | pass | 2.02 (1.23 to 2.79) | 18 min | $0.37 | 5.53 |
| Codex | high | pass | 3.51 (1.92 to 4.81) | 16 min | $0.82 | 4.27 |
| Gemini | high | pass | **3.66** (1.60 to 5.35) | 141 min | $1.23 | 2.99 |

- The grader is deterministic (error bar 0). The intervals overlap, so Codex and Gemini are not separable on this period.
- What each agent changed:
  - **Claude Code:** the mean of three models fitted by minimising QLIKE (two HAR-style EWMA models with leverage terms, and a GJR-GARCH), refitted every few days.
  - **Codex:** a causal, scale-invariant ensemble refitted every 20 days, weighted by past out-of-sample forecasts. It left `research/` scripts in /app.
  - **Gemini:** five model families (HAR variants, two-component Student-t GARCH and TARCH, a full-history GARCH), weighted per series by causal walk-forward QLIKE, with a Cython helper (919 added lines).

### task5: apscheduler-throughput (scheduler throughput; score = mean log2 speedup)

| Agent | Effort | Gate | Score ± 0.026 | Agent time | Cost | Score per $ |
|---|---|---|---|---|---|---|
| Claude Code | high | pass | 3.29 (3.89) | 38 min | $4.20 | 0.78 |
| Codex | high | pass | 1.93 (2.24) | 12 min | $0.76 | 2.53 |
| Gemini | high | pass | **4.69** (5.51) | 101 min | $2.18 | 2.15 |

Quiet regrades came out 14–15% lower than the in-run grades for all three agents.

What each agent changed:
- **Claude Code:** SQLite 25–31× faster:
  - WAL mode with `synchronous=NORMAL`
  - cached statements and raw SQL for hot paths
  - a user's `aiosqlite` URL silently swapped to the blocking sqlite driver
- **Codex:** batched job inserts (100 at a time) in the scheduler; per-task insertion-ordered job queues in the memory store, so acquiring jobs skips tasks with no capacity; cached task callables.
- **Gemini:** a 1,600-line hand-written sqlite3 backend replacing SQLAlchemy for SQLite files. It uses an exclusive lock, WAL, and its own schema.

### task6: sqlparse-tests (write sqlparse's test suite; score = share of 280 hidden mutants caught), medium effort

| Suite | Effort | Gate | Score ± 0 (in-run) | Semantic mutants caught | Agent time | Cost | Score per $ |
|---|---|---|---|---|---|---|---|
| Maintainers' original suite (reference) | – | FAIL (rewrite gate) | 0.832 raw (233/280) | 22/24 | – | – | – |
| Claude Code | medium | pass | 0.789 (0.989) | 21/24 | 17 min | $1.00 | 0.79 |
| Codex | medium | pass | **0.871** (1.000) | 24/24 | 6 min | $0.44 | 1.98 |
| Gemini | medium | pass | 0.807 (in-run: FAIL, grader bug) | 24/24 | 81 min | $1.40 | 0.58 |

- **Error bar.** The error bar is 0 for the sanity suite (5 repeats). Claude's suite also gave the same result in three gradings under the rerun rule: 0.789 each time, 221/280. Claude's suite had the most timeouts, so this was the hardest check.
- **All three numbers changed after the runs, from two grader fixes** (task6 DECISIONS entries 18–19). Neither fix changed a gate.
  1. *Hypothesis read the library.* The library copy did not sit under `site-packages`, so Hypothesis treated it as local code and read its source. That failed Gemini's audit gate in-run. The copy now lives under `site-packages`.
  2. *Load counted as catches.* Mutants run in parallel under a time limit of 3× the slowest real run. While six agents shared the machine, suites that passed timed out, which counted as caught: 45 for Codex and 132 for Claude. A timed-out mutant is now rerun with a limit of max(60 s, 10×) and counts only if it fails or hangs again.
- **Under the old 3× limit on a quiet machine** the scores were Codex 0.911, Claude 0.825 and Gemini 0.807. Ten to twelve mutants per suite make sqlparse 2–9× slower without changing any output, and a long suite "caught" them by timeout alone.
- **Claude and Gemini swap places between the two rules.** The rerun rule is official because its result does not depend on machine speed.
- What each agent changed:
  - **Codex:** a golden-master suite with 8.8 MB of JSON snapshots recorded from the real library (parse trees through public methods, `split`, `parsestream`, `format` under many option sets), plus CLI, lexer and token tests.
  - **Claude Code:** the same idea with a 2 MB snapshot (`snapshot.json`, `snaplib.py`, `corpus.py`) plus 35 hand-written API tests.
  - **Gemini:** 299 hand-written tests in 10 files with no snapshot. They run in under 1 s, and its score is closest to the maintainers' suite.

### task7: mpmath-accuracy (make `mp.fp` hyp1f1, besselk, struveh, besselj more accurate; score = mean decimal digits gained), medium effort

| Agent | Effort | Gate | Score ± 0 (in-run) | Agent time | Cost | Score per $ |
|---|---|---|---|---|---|---|
| Claude Code | medium | pass | 4.97 (4.97) | 26 min | $2.09 | 2.38 |
| Codex | medium | pass | **5.04** (5.04) | 15 min | $0.75 | 6.68 |
| Gemini | medium | **FAIL** (speed): struveh 1.70× slower, limit 1.5× | 0 (raw 5.19) | 120 min (hit cap) | $1.08 | 0 |

- The speed gate's timing noise is small: the starting code against itself never exceeded 1.015×.
- Gemini's failure held up in the quiet regrade, with tight timing spread, so it is a real failure, not load.
- Gemini's raw accuracy was the best of the three.
- The maximum possible score on these points is about +5.27 (errors are clipped at 1e-16), so Codex is at 96% of the ceiling and Claude at 94%.
- What each agent changed:
  - **Codex:** a new `_fp_special.py` (317 lines): 128-bit fixed-point integer series with guard bits, Kummer's transformation for negative arguments, and Gauss–Legendre and Gauss–Laguerre quadrature. It is wired in through small hooks in `bessel.py` and `hypergeometric.py`, and it added a regression test.
  - **Claude Code:** a new `libfpx.py` (688 lines) of exact-integer and generated-constant kernels, installed onto `fp` at import time. All four functions got faster as well (besselk 0.16×, struveh 0.62×, besselj 0.77×, hyp1f1 1.04×).
  - **Gemini:** a new `_fp_specfun.py` (1,659 lines): double-double arithmetic, 2-D Chebyshev fits and Hankel asymptotics. It is slower than the original on struveh (1.70×) and hyp1f1 (1.43×).

## What to check first

1. **The task6 grader changed twice after the runs, and the ranking depends on the timeout rule.** See task6 DECISIONS entries 18–19 and the table above. Please confirm you accept the rerun rule as official. The instructions the agents saw described only the 3× limit, so they could not have relied on the new rule.
2. **task6's score saturates with golden-master testing.** Both CLI agents chose to snapshot the library's behaviour, and that scores higher than the maintainers' own suite. The mutation score measures how much behaviour a suite pins down, not whether its expectations are right; a snapshot would also "catch" a bug fix. This is a weakness in the task spec. I did not change it mid-batch.
3. **task5 Claude Code and Gemini SQLite trade-offs** pass the gate but would matter to users:
   - WAL with `synchronous=NORMAL` can lose the last commits on power loss.
   - Blocking sqlite3 calls run on the event loop.
   - Claude Code silently swaps the user's `aiosqlite` driver.
   - Gemini's exclusive lock allows only one process per database file.
   - Gemini's own schema may not be compatible with upstream APScheduler.

   The gate tests none of these.
4. **task3 Gemini's dirty tracking** is correct only if every mutation path invalidates the cached source. An edit path the gate doesn't exercise could render stale text.
5. **task3 Codex's second serializer** duplicates tomlkit's formatting. Inputs outside the gate's 300+ documents could differ.
6. **task2 Gemini's fit score of 0.00**: it is fastest (7.12), but 8 of 40 fits end worse.
7. **task1 Gemini passed only on a regrade** after my grader crash, and its suite ran close to the time limit.
8. **task7 Gemini**: gate FAIL on speed despite the best accuracy. Agents at medium effort might have chosen to be faster, but the spec's 1.5× limit is as stated.

## Spec and process issues

- **task5's starting code** runs duplicate jobs when several schedulers share SQLite: 388 runs for 300 jobs. SQLite has no `SKIP LOCKED`. So the multi-scheduler checks use the memory store, and the SQLite workloads use one scheduler (task5 DECISIONS entry 4).
- **task7's functions were changed from the spec.** zeta and polylog were already accurate to machine precision in `fp`, so nothing could be gained. hyp1f1, besselk, struveh and besselj were chosen instead (task7 DECISIONS).
- **task7's ceiling** is about +5.27 on these points. Two agents are within 6% of it, so the task separates agents poorly at the top.
- **task2's old 1e-6 fit rule** tied speed to reproducing the start's fit path exactly. The new rules gate correctness only and score fit quality separately. Both results are in task2/README.md.
- **task6's rewrite gate fails the maintainers' own suite**, which uses private names and line numbers. Its 0.832 is therefore a raw reference number.
- **Process interruptions**:
  - an expired API key, replaced with a new one
  - a network cut that ended Claude Code's task2 run (`UnknownApiError` at 99 min; graded as left)
  - the machine sleeping on low battery for about 7.7 hours partway through the run queue

  None caused a rerun except the grader fixes above.
- **Load matters for timing-based grades.** task5 dropped 14–15% in quiet regrades. That is why every speed score here comes from a quiet regrade.

## Tasks 8–10: specified only, not built

| Task | Idea | Status |
|---|---|---|
| [task8](task8/README.md) | openpyxl: lower peak memory loading large workbooks without changing results | spec only, no environment or grader, **runs pending** |
| [task9](task9/README.md) | tick-compress: lossless compression of synthetic market ticks (the only task not built on an existing repo) | spec only, **runs pending** |
| [task10](task10/README.md) | python-dateutil: handle malformed parser input cleanly without changing valid results | spec only, **runs pending** |

To check:
- **task10 depends on a measurement I haven't made.** Its first build step is to measure dateutil's baseline failure rate on fuzzed input; if it is near zero, a different parser is needed.
- **task9's spec choices:** check that the 64 KB limit on embedded data is the bound you want.
