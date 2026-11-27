# task5: apscheduler-throughput: make APScheduler 4 process more jobs per second

Increase jobs-per-second throughput of APScheduler 4 (memory and SQLite stores, bursts of short jobs, interval and date triggers, three schedulers sharing one memory store) without breaking exactly-once, never-early, results and events. Score = mean log2 throughput gain over 5 workloads. 3-hour agent cap.

**Scoring:** continuous.
Task source: `tasks/apscheduler-throughput/`. Validity card: [VALIDITY.md](VALIDITY.md). Decisions: [DECISIONS.md](DECISIONS.md).

## Results (all runs so far)

| Agent (model) | Run | Effort | Gate | Score (in-run in brackets) | Agent time | Cost | Score per $ | Ended by |
|---|---|---|---|---|---|---|---|---|
| Claude Code (claude-sonnet-5.5) | run1 | high | pass | 3.29 (3.89) | 38 min | $4.20 | 0.78 | agent stopped |
| Codex (gpt-6.1-sol) | run1 | high | pass | 1.93 (2.24) | 12 min | $0.76 | 2.53 | agent stopped |
| Gemini (Terminus 2) (gemini-4-carbon) | run1 | high | pass | 4.69 (5.51) | 101 min | $2.18 | 2.15 | agent stopped |

Run folders: [`claude-code_run1/`](claude-code_run1/), [`codex_run1/`](codex_run1/), [`gemini_run1/`](gemini_run1/) (grade.json, reward.json, final.diff, timeline.md).
