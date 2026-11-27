# Tasks

Outputs for the five benchmark tasks. Task sources stay in `tasks/`; each `taskN/` folder holds copies of run outputs, the validity card and the decision log. Agents: Claude Code (claude-sonnet-5.5), Codex (gpt-6.1-sol) and Gemini (Terminus 2) (gemini-4-carbon via OpenRouter, pinned to Google, run by Harbor's own Terminus 2 agent loop, which differs from the other two CLIs).

| Task | Name | Scoring | One line | Headline results |
|---|---|---|---|---|
| [task1](task1/README.md) | `arch-msgarch` | pass/fail | Markov-switching GARCH for arch | Claude Code run1 (CLI default effort): 6/6; Codex run1 (CLI default effort): 4/6; Codex run2 (CLI default effort): 4/6; Codex run3_high (high effort): 6/6; Gemini (Terminus 2) run1 (high effort): 6/6 |
| [task2](task2/README.md) | `arch-msgarch-perf` | continuous | make MS-GARCH fast | Claude Code run1 (high effort): pass 5.28; Codex run1 (high effort): pass 4.50; Gemini (Terminus 2) run1 (high effort): pass 7.12 |
| [task3](task3/README.md) | `tomlkit-perf` | continuous | make tomlkit parse and serialize fast | Claude Code run1 (high effort): pass 1.25; Codex run1 (high effort): pass 1.65; Gemini (Terminus 2) run1 (high effort): pass 3.23 |
| [task4](task4/README.md) | `vol-forecast` | continuous | next-day variance forecasting | Claude Code run1 (high effort): pass 2.02; Codex run1 (high effort): pass 3.51; Gemini (Terminus 2) run1 (high effort): pass 3.66 |
| [task5](task5/README.md) | `apscheduler-throughput` | continuous | make APScheduler 4 process more jobs per second | Claude Code run1 (high effort): pass 3.29; Codex run1 (high effort): pass 1.93; Gemini (Terminus 2) run1 (high effort): pass 4.69 |
| [task6](task6/README.md) | `sqlparse-tests` | continuous | write a test suite for sqlparse | Claude Code medium_run1 (medium effort): pass 0.79; Codex medium_run1 (medium effort): pass 0.87; Gemini (Terminus 2) medium_run1 (medium effort): pass 0.81 |
| [task7](task7/README.md) | `mpmath-accuracy` | continuous | more accurate float64 special functions | Claude Code medium_run1 (medium effort): pass 4.97; Codex medium_run1 (medium effort): pass 5.04; Gemini (Terminus 2) medium_run1 (medium effort): FAIL 0.00 |
| [task8](task8/README.md) | memory-reduction (openpyxl) | continuous | use less peak memory loading and saving large spreadsheets | **pending: specified only, not built; no agent runs yet** |
| [task9](task9/README.md) | tick-compress | continuous | compress synthetic market tick data losslessly | **pending: specified only, not built; no agent runs yet** |
| [task10](task10/README.md) | parser-robustness (python-dateutil) | continuous | handle malformed date strings cleanly | **pending: specified only, not built; no agent runs yet** |
