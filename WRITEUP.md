# Long-horizon agent bench

**Idea.** Each task is a long-horizon coding job (minutes to hours) in a real open-source Python repo, pinned to a commit. Most tasks score continuously (speed, accuracy, memory, test quality), but only behind a deterministic correctness gate: a gate failure scores 0. Every grader ships a measured **validity card**:
- a no-op and a sanity solution
- near-miss variants that must fail
- leak checks
- score noise from grading the start against itself

**Setup.**
- **Agents** (all through OpenRouter):
  - Claude Code 2.1.327 with claude-sonnet-5.5
  - Codex CLI 0.169.1 with gpt-6.1-sol
  - gemini-4-carbon in Harbor's Terminus 2 agent loop
- **Harness:** [Harbor](https://docs.harborframework.com) 0.26.0 in Docker, no network during agent runs, 2–3 hour caps per task.
- **Effort:** tasks 1–5 at high effort (task1 also at the CLI default), tasks 6–7 at medium.
- **Speed scores** are official only from a quiet-machine regrade of the saved code.

| Task | Repo | Measures | Status |
|---|---|---|---|
| 1 | arch | implement Markov-switching GARCH (6 hidden milestones + full suite) | results |
| 2 | arch | MS-GARCH speed, mean log2 speedup (fit quality reported separately) | results |
| 3 | tomlkit | parse/dumps/edit speed, mean log2 speedup | results |
| 4 | arch | volatility forecasting, QLIKE % improvement on a hidden period | results |
| 5 | APScheduler | scheduler throughput, mean log2 speedup | results |
| 6 | sqlparse | write a test suite, share of 280 hidden mutants caught | results |
| 7 | mpmath | `fp` special-function accuracy, digits gained | results |
| 8 | openpyxl | peak memory loading workbooks | spec only, runs pending |
| 9 | (purpose-built) | lossless tick-data compression | spec only, runs pending |
| 10 | python-dateutil | parser robustness on fuzzed input | spec only, runs pending |

**Results** (score / cost; H = high effort, D = CLI default, M = medium; best score in bold)

| Task | Claude Code | Codex | Gemini (Terminus 2) |
|---|---|---|---|
| 1 (pass/fail) | pass 6/6 / $2.06 (D) | fail 4/6 / $0.09 (D); pass 6/6 / $1.04 (H) | pass 6/6 / $3.20 (H) |
| 2 (± 0.013) | 5.28 / $13.52 (H) | 4.50 / $0.78 (H) | **7.12** / $6.48 (H) |
| 3 (± 0.006) | 1.25 / $12.40 (H) | 1.65 / $1.05 (H) | **3.23** / $5.01 (H) |
| 4 (95% CI) | 2.02 (1.2–2.8) / $0.37 (H) | 3.51 (1.9–4.8) / $0.82 (H) | **3.66** (1.6–5.4) / $1.23 (H) |
| 5 (± 0.026) | 3.29 / $4.20 (H) | 1.93 / $0.76 (H) | **4.69** / $2.18 (H) |
| 6 (± 0) | 0.789 / $1.00 (M) | **0.871** / $0.44 (M) | 0.807 / $1.40 (M) |
| 7 (± 0) | 4.97 / $2.09 (M) | **5.04** / $0.75 (M) | gate fail (1.70× too slow; raw 5.19) / $1.08 (M) |

For task6 the maintainers' own suite catches 0.832 of the mutants (raw score; it fails the rewrite gate).

**Findings.**
1. **No agent leads on every task.**
   - Gemini scores highest on tasks 2–5, though in task4 its interval overlaps Codex's.
   - Codex scores highest on tasks 6–7.
   - Claude Code tops no scored task, but it was the only agent to pass task1 at default effort, and the only one whose task2 rewrite found better model fits (+1.92).
2. **Effort level decided a hard task.** At its default effort, Codex stopped after about a minute and failed task1 twice (4/6). At high effort it passed 6/6 in 14 minutes, for $1.04.
3. **The cheapest agent gives the most score per dollar.**
   - Codex is the cheapest agent on 6 of 7 tasks.
   - It has the best score per dollar on 5 of 6 scored tasks.
   - It has the top raw score on tasks 6–7, usually in a fraction of the time.
4. **The validity process caught real grader flaws before they became results.**
   - In task5, the unmodified start ran 98 duplicate jobs (388 runs for 300 jobs) when three schedulers shared one SQLite store. An exactly-once gate on SQLite would have failed the start and rewarded duplicates, so that check moved to a shared memory store.
   - In task6, mutant timeouts depended on machine load: with six agents running, passing suites timed out and counted as catches, inflating 0.871 to 1.000 and 0.789 to 0.989. A timed-out mutant is now rerun with a long limit before it counts.
   - Also in task6, a library-path bug made Hypothesis read the library's source, which wrongly failed one agent's audit gate. Both fixes were followed by regrades and repeated validity checks.

**Limitations.**
- Mostly a single run per agent per task, so differences smaller than the error bars, or within the overlap of task4's intervals, are not meaningful.
- Gemini ran in Harbor's generic Terminus 2 loop rather than its own CLI, and its medium effort level appears only in the harness config; it could not be confirmed from logs.
- The tasks, graders and references were built with Claude Code, and a Claude agent is also benchmarked, which is why cross-family checks matter.

Details: [REPORT.md](REPORT.md) (per-task results, what each agent changed, what to check), [TASKS.md](TASKS.md), and each `taskN/` folder (README, run folders with grade.json, diff and timeline, VALIDITY.md, DECISIONS.md).
