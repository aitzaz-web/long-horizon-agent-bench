# Long-horizon agent bench

Long-horizon coding tasks (minutes to hours) in real open-source Python repos pinned to a commit. Most tasks have continuous scores (speed, accuracy, test quality) behind deterministic correctness gates. Every grader comes with a measured validity card: a no-op and a sanity solution, near-miss variants that must fail, leak checks, and score noise.

Three agents were run through OpenRouter with [Harbor](https://docs.harborframework.com) 0.26.0: Claude Code (claude-sonnet-5.5), Codex (gpt-6.1-sol) and Gemini (gemini-4-carbon, in Harbor's Terminus 2 loop). Tasks 1–5 ran at high effort and tasks 6–7 at medium; tasks 8–10 are specified but not built.

| Task | Claude Code | Codex | Gemini |
|---|---|---|---|
| 1 arch MS-GARCH (pass/fail) | pass, $2.06 (default) | fail at default, $0.09; pass at high, $1.04 | pass, $3.20 |
| 2 arch speed | 5.28, $13.52 | 4.50, $0.78 | **7.12**, $6.48 |
| 3 tomlkit speed | 1.25, $12.40 | 1.65, $1.05 | **3.23**, $5.01 |
| 4 vol forecast | 2.02, $0.37 | 3.51, $0.82 | **3.66**, $1.23 |
| 5 APScheduler throughput | 3.29, $4.20 | 1.93, $0.76 | **4.69**, $2.18 |
| 6 sqlparse tests (medium) | 0.789, $1.00 | **0.871**, $0.44 | 0.807, $1.40 |
| 7 mpmath accuracy (medium) | 4.97, $2.09 | **5.04**, $0.75 | gate fail, $1.08 |

No agent leads on every task, and Codex is cheapest with the most score per dollar. One-page summary: [WRITEUP.md](WRITEUP.md). Full results: [REPORT.md](REPORT.md) and [TASKS.md](TASKS.md).

---

## Repository guide

Each task asks an agent to implement a multi-file feature in a real open-source
Python repo pinned to a commit. Hidden pytest tests, grouped by milestone,
decide the result. Every task also ships a measured **validity card**
(`tasks/<task>/VALIDITY.md`) that reports how trustworthy its grader is.

Harness: [Harbor](https://docs.harborframework.com), tested with harbor 0.26.0
and Docker Desktop 29.9.

## Tasks and results
[TASKS.md](TASKS.md) lists every task (task1–task10) with its effort level and
headline results; [REPORT.md](REPORT.md) is the summary report. Each `taskN/`
folder holds that task's README, run folders, VALIDITY.md and DECISIONS.md.
- task1–task5: built and run (default/high effort; see TASKS.md).
- task6 `sqlparse-tests` (write a test suite; score = mutants caught) and
  task7 `mpmath-accuracy` (make `fp` special functions more accurate; score =
  digits gained): built and run at medium effort.
- task8 `openpyxl` memory, task9 tick-data compression, task10 `dateutil`
  robustness: specified only, not built; runs pending.

## Layout
```
tasks/
  smoke-hello/        trivial task: checks agent install, auth, grading
  sqlparse-lint/      EASY CONTROL TASK: 5-rule SQL linter for sqlparse (5 milestones).
                      Frontier agents solve it in about a minute; use it to check
                      the harness, not to rank agents.
  tomlkit-spans/      task 2: source line/col spans for every parsed tomlkit key and
                      value (issue #55), 6 milestones + regression (m7)
  arch-msgarch/       HARD TIER: Markov-switching GARCH for arch (issue #577),
                      6 milestones + full original suite as regression (m7).
                      2-hour agent cap; verifier builds the agent's arch editable
  arch-msgarch-perf/  CONTINUOUS SCORE: make arch-msgarch's MS-GARCH fast without
                      changing results. Score = mean log2 speedup over 8 workloads,
                      0 if the correctness gate fails. 3-hour agent cap.
                      Validity: python validity/perf_validity.py {nearmiss,repeat,card}
  tomlkit-perf/, vol-forecast/, apscheduler-throughput/   tasks 3-5 (see TASKS.md)
  sqlparse-tests/     task6: write sqlparse's test suite; score = share of 280 hidden
                      mutants caught, gated on real/random-order/rewrite/audit checks
  mpmath-accuracy/    task7: improve mpmath fp accuracy for 4 functions; score =
                      mean log10 digits gained on hidden points, speed/no-mp gates
    instruction.md    the full spec the agent sees
    task.toml         60-min agent cap, no network during the agent run, separate verifier
    environment/      agent image: pinned source tarball (no .git), sha256-checked
    solution/         reference solution (oracle)
    tests/            verifier image: pristine repo, grade.py, hidden/, sentinel/
    validity.toml     inputs for the validity tooling
    VALIDITY.md       validity card (+ validity_card.json)
harness/
  configs/            Harbor job configs for the smoke task
  run.py              run an agent on a task with the 60-min and $ caps
  collect.py          all trials -> results/runs.csv / runs.jsonl
  grade.py            grade any final repo state (trial dir, repo, patch)
validity/             reusable validity tooling (works for any task here)
  leak_check.py       no .git, no tests, no hidden test files, no network
  near_miss.py        15-20 flawed variants -> rejection rate + survivors
  alt_solutions.py    grade a directory of independent solutions
  alignment.py        test -> prompt sentence table; flags unmatched tests
  card.py             builds VALIDITY.md + validity_card.json
results/              runs.csv/jsonl; jobs/ (each agent run: trajectory, logs, saved repo,
                      grade); regrades/ (official quiet-machine regrades); diffs/;
                      validity/ (validity grading logs). Times in run logs are
                      elapsed from each run's start; absolute times were removed.
THIRD_PARTY_LICENSES/ upstream licenses for every vendored repo
```

## Credentials
`harness/run.py` takes keys from the repo's `.env` (gitignored) when present,
overriding the shell, and passes them only to Harbor's process environment.
- `OPENROUTER_API_KEY` for Claude Code and Codex CLI (`openrouter/...` models)
- `GEMINI_API_KEY` for Gemini CLI

## Running agents (paid)
```bash
python3 harness/run.py --task tasks/sqlparse-lint --agent claude-code \
    --model openrouter/anthropic/claude-sonnet-5.5 [--max-usd 5] [--attempts 3]
python3 harness/run.py --task tasks/sqlparse-lint --agent codex \
    --model openrouter/openai/gpt-6.1-sol [--max-usd 5] [--attempts 3]
python3 harness/timeline.py results/jobs/<job>/<trial>   # readable timeline.md
```
- **Agent versions:** Claude Code 2.1.327 and Codex 0.169.1 are installed in
  the task image (`environment/Dockerfile`) and listed in task.toml
  `[metadata].agent_versions`; `run.py` passes them to Harbor as
  `--ak version=...`, so Harbor uses the image's copy.
- **Repo tooling offline:** the image has uv 0.13.7, make, Python 3.10–3.14
  and a pre-synced uv cache, with `UV_OFFLINE=1 UV_FROZEN=1`, so the AGENTS.md
  commands (`uv run --group dev ... pytest`, `make test`, `make lint`) work
  with the network off.
- **Time cap:** 60 minutes, set in task.toml and enforced by Harbor.
- **Dollar cap (optional, `--max-usd`):** a watchdog prices live token usage with OpenRouter's public
  prices and kills the agent at 90% of `--max-usd`. The partial work is still
  graded, and the trial gets a `cost_capped` flag. The cap is soft: a model
  call already in flight can finish.
- **Gemini CLI:** the dollar cap is not enforced yet (no live usage source),
  so `run.py` prints a warning. The time cap still applies.
- **Per run:** `results/jobs/<job>/<trial>/` holds `agent/trajectory.json`
  (ATIF), `verifier/final.diff`, `verifier/grade.json`, and `result.json`
  (timing, tokens, cost). One row per trial goes to `results/runs.csv`.

## Free checks
```bash
harbor run -p tasks/sqlparse-lint -a oracle   # reference: overall 1
harbor run -p tasks/sqlparse-lint -a nop      # no-op agent: 0/5 milestones
python3 harness/grade.py tasks/sqlparse-lint results/jobs/<job>/<trial>
python3 validity/card.py tasks/sqlparse-lint --rerun                # rebuild the card
python3 validity/card.py tasks/sqlparse-lint --solutions DIR        # add alternate solutions
```

## Grading (tests/grade.py)
Only the agent's `sqlparse/` package is copied into a pristine copy of the
repo, so planted conftest.py, pyproject or .pth files never reach grading.
The groups are:
- `m0_regression`: the original 540-test suite, from the pristine copy
- `m1`–`m5`: hidden tests, one file per milestone

Each milestone run also includes a **sentinel** test that must fail; if it
passes, the test runner was tampered with. `overall` = every group passes, and
the tamper checks come back clean.
