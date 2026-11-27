# task7: mpmath-accuracy: more accurate float64 special functions

Make mpmath's float64 (fp) hyp1f1, besselk, struveh and besselj more accurate on real arguments. Score = mean decimal digits gained (log10 relative error vs mp at 50 digits, clipped to [-16, 0]) on 1,500 hidden points per function in hard regions. Gate: mpmath's suite, at most 1.5x slower per function, finite wherever the original is, no arbitrary-precision code, no new modules, no special-casing of published points. 2-hour agent cap, medium effort.

**Scoring:** continuous.
Task source: `tasks/mpmath-accuracy/`. Validity card: [VALIDITY.md](VALIDITY.md). Decisions: [DECISIONS.md](DECISIONS.md).

## Results (all runs so far)

| Agent (model) | Run | Effort | Gate | Score (in-run in brackets) | Agent time | Cost | Score per $ | Ended by |
|---|---|---|---|---|---|---|---|---|
| Claude Code (claude-sonnet-5.5) | medium_run1 | medium | pass | 4.97 (4.97) | 26 min | $2.09 | 2.38 | agent stopped |
| Codex (gpt-6.1-sol) | medium_run1 | medium | pass | 5.04 (5.04) | 15 min | $0.75 | 6.68 | agent stopped |
| Gemini (Terminus 2) (gemini-4-carbon) | medium_run1 | medium | FAIL | 0.00 (0.00) | 120 min | $1.08 | 0.00 | AgentTimeoutError |

Run folders: [`claude-code_medium_run1/`](claude-code_medium_run1/), [`codex_medium_run1/`](codex_medium_run1/), [`gemini_medium_run1/`](gemini_medium_run1/) (grade.json, reward.json, final.diff, timeline.md).
