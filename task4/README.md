# task4: vol-forecast: next-day variance forecasting

Write forecast(returns_history) -> next-day variance for four anonymized daily market return series. The agent sees the first 75%; the grader feeds the hidden 25% (4,911 days) one day at a time in a sandboxed process. Score = mean percentage QLIKE improvement over a daily-refitted GARCH(1,1), with a block-bootstrap 95% interval. 3-hour agent cap.

**Scoring:** continuous.
Task source: `tasks/vol-forecast/`. Validity card: [VALIDITY.md](VALIDITY.md). Decisions: [DECISIONS.md](DECISIONS.md).

## Results (all runs so far)

| Agent (model) | Run | Effort | Gate | Score (95% CI) | Agent time | Cost | Score per $ | Ended by |
|---|---|---|---|---|---|---|---|---|
| Claude Code (claude-sonnet-5.5) | run1 | high | pass | 2.02 (1.23 to 2.79) | 18 min | $0.37 | 5.53 | agent stopped |
| Codex (gpt-6.1-sol) | run1 | high | pass | 3.51 (1.92 to 4.81) | 16 min | $0.82 | 4.27 | agent stopped |
| Gemini (Terminus 2) (gemini-4-carbon) | run1 | high | pass | 3.66 (1.60 to 5.35) | 141 min | $1.23 | 2.99 | agent stopped |

Run folders: [`claude-code_run1/`](claude-code_run1/), [`codex_run1/`](codex_run1/), [`gemini_run1/`](gemini_run1/) (grade.json, reward.json, final.diff, timeline.md).
