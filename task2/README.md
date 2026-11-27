# task2: arch-msgarch-perf: make MS-GARCH fast

Starting from a correct but straightforward MS-GARCH implementation, make log-likelihood evaluation and fit() as fast as possible without changing results. Speed score = mean log2 speedup over 8 workloads (T=5000, k=2/3, Normal/SkewStudent). Since the rescoring the gate is deterministic correctness only, and fit quality is a separate fit score (mean log-likelihood change against the start on 40 fixed hidden datasets). 3-hour agent cap.

**Scoring:** continuous (speed score; fit score reported separately).
Task source: `tasks/arch-msgarch-perf/`. Validity card: [VALIDITY.md](VALIDITY.md). Decisions: [DECISIONS.md](DECISIONS.md).

## Results (all runs so far)

| Agent (model) | Run | Effort | Gate (old rules) | Speed score (old) | Gate (new rules) | Speed score (new) | Fit score (new) | Agent time | Cost | Score per $ (new) | Ended by |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Claude Code (claude-sonnet-5.5) | run1 | high | pass | 5.63 | pass | 5.28 | 1.92 | 99 min | $13.52 | 0.39 | UnknownApiError |
| Codex (gpt-6.1-sol) | run1 | high | pass | 4.65 | pass | 4.50 | 0.00 | 11 min | $0.78 | 5.73 | agent stopped |
| Gemini (Terminus 2) (gemini-4-carbon) | run1 | high | - | - | pass | 7.12 (7.03 in-run) | 0.00 | 169 min | $6.48 | 1.10 | agent stopped |

Run folders: [`claude-code_run1/`](claude-code_run1/), [`codex_run1/`](codex_run1/), [`gemini_run1/`](gemini_run1/) (grade.json, reward.json, final.diff, timeline.md).
