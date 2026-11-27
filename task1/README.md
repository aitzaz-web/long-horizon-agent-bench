# task1: arch-msgarch: Markov-switching GARCH for arch

Implement a Markov-switching GARCH volatility process (MSGARCH) in the arch package, integrated with its mean models, distributions, fix(), fit(), results, simulation and forecasting (arch issue #577). Hidden tests in 6 milestones plus arch's full original suite as a 7th; the task passes only if all 7 pass. 2-hour agent cap.

**Scoring:** pass/fail.
Task source: `tasks/arch-msgarch/`. Validity card: [VALIDITY.md](VALIDITY.md). Decisions: [DECISIONS.md](DECISIONS.md).

## Results (all runs so far)

| Agent (model) | Run | Effort | Milestones (of 6) | Pass | Agent time | Cost | Ended by |
|---|---|---|---|---|---|---|---|
| Claude Code (claude-sonnet-5.5) | run1 | CLI default | 6 | yes | 26 min | $2.06 | agent stopped |
| Codex (gpt-6.1-sol) | run1 | CLI default | 4 | no | 1 min | $0.09 | agent stopped |
| Codex (gpt-6.1-sol) | run2 | CLI default | 4 | no | 1 min | $0.11 | agent stopped |
| Codex (gpt-6.1-sol) | run3_high | high | 6 | yes | 14 min | $1.04 | agent stopped |
| Gemini (Terminus 2) (gemini-4-carbon) | run1 | high | 6 | yes | 120 min | $3.20 | AgentTimeoutError |

Run folders: [`claude-code_run1/`](claude-code_run1/), [`codex_run1/`](codex_run1/), [`codex_run2/`](codex_run2/), [`codex_run3_high/`](codex_run3_high/), [`gemini_run1/`](gemini_run1/) (grade.json, reward.json, final.diff, timeline.md).
