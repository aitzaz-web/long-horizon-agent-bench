# task3: tomlkit-perf: make tomlkit parse and serialize fast

Make tomlkit.parse, dumps and as_string after edits as fast as possible with byte-identical results. Score = mean log2 speedup over 15 workloads (5 stored documents x 3 operations). Gate: tomlkit's suite with toml-test, byte-for-byte comparison with the start on 300+ fresh documents, public API, pure Python, no caching, no special-casing. 3-hour agent cap.

**Scoring:** continuous.
Task source: `tasks/tomlkit-perf/`. Validity card: [VALIDITY.md](VALIDITY.md). Decisions: [DECISIONS.md](DECISIONS.md).

## Results (all runs so far)

| Agent (model) | Run | Effort | Gate | Score (in-run in brackets) | Agent time | Cost | Score per $ | Ended by |
|---|---|---|---|---|---|---|---|---|
| Claude Code (claude-sonnet-5.5) | run1 | high | pass | 1.25 (1.27) | 99 min | $12.40 | 0.10 | agent stopped |
| Codex (gpt-6.1-sol) | run1 | high | pass | 1.65 (1.74) | 12 min | $1.05 | 1.57 | agent stopped |
| Gemini (Terminus 2) (gemini-4-carbon) | run1 | high | pass | 3.23 (3.24) | 141 min | $5.01 | 0.64 | agent stopped |

Run folders: [`claude-code_run1/`](claude-code_run1/), [`codex_run1/`](codex_run1/), [`gemini_run1/`](gemini_run1/) (grade.json, reward.json, final.diff, timeline.md).
