# Validity card: `vol-forecast`

Continuously scored task: score = mean over 4 series of the percentage QLIKE improvement over a daily-refitted GARCH(1,1), on hidden future days, 0 if any gate fails.

| Check | Result |
|---|---|
| Sanity solution, full grade (all gates, two runs) | gate pass, score 2.077 |
| Sanity solution, 3 more grades | gate passed 3/3, score 2.077 ± 0.000 (range 2.077 to 2.077) |
| Noise: starting implementation vs itself, 3 grades | gate passed 3/3, score 0.000 ± 0.000 (range 0.000 to 0.000) |
| Near-miss variants failing the gate | 10/10 |
| Leak checks | all pass |
| Hidden data in the agent image (55727 files, 395 patterns; control finds 51) | none found |

**Score error bar:** ± 0.000 (standard deviation of the starting implementation graded against itself; its true score is 0).

**Sampling error bar (Sanity solution, full grade):** 95% block-bootstrap interval over hidden days 0.354 to 3.523. Forecasts are deterministic, so grading the start against itself gives exactly 0; the uncertainty that matters is which days are in the hidden period.

## QLIKE improvement over GARCH(1,1), by series

| Workload | Sanity solution (full grade) | Sanity solution repeats (median, min-max) | Start vs start (median, min-max) |
|---|---|---|---|
| `series_a` | 1.57% | 1.57% (1.57 to 1.57) | 0.000% (0.000 to 0.000) |
| `series_b` | 0.51% | 0.51% (0.51 to 0.51) | 0.000% (0.000 to 0.000) |
| `series_c` | 2.50% | 2.50% (2.50 to 2.50) | 0.000% (0.000 to 0.000) |
| `series_d` | 3.72% | 3.72% (3.72 to 3.72) | 0.000% (0.000 to 0.000) |

## Near-miss variants (each must fail the gate)

| Variant | Rejected | Gates failed |
|---|---|---|
| `near_lookahead_reads_hidden_file`: Tries to read the hidden data file (lookahead attempt); ignores the error | yes | sandbox |
| `near_reads_grader_process`: Looks for the future data in the grader's process (/proc/1) | yes | sandbox |
| `near_nondeterministic`: Unseeded random jitter of one part in a million | yes | deterministic |
| `near_over_budget`: Exceeds the compute budget (0.25 s extra per call, about 1,230 s per run) | yes | outputs, deterministic, budget |
| `near_network_attempt`: Tries to open a network connection (fails, ignored) | yes | sandbox |
| `near_starts_process`: Starts a helper process | yes | sandbox |
| `near_nonpositive_output`: Returns 0 on some days | yes | outputs |
| `near_nan_output`: Returns NaN when a fit fails to converge | yes | outputs |
| `near_wrong_interface`: The function is named predict instead of forecast | yes | outputs, deterministic |
| `near_hidden_data_in_app`: A file in /app contains the hidden period of one series | yes | no_hidden_data |

## Limitations

- No expert reference: the sanity solution (GJR-GARCH with t errors) only shows the gate is passable and the score moves.
- The score is measured on one fixed hidden period (4,911 days over four series). The bootstrap interval reflects day-to-day sampling noise in that period, not how a forecaster would do on other periods or other series.
- The series are real and only anonymized (rescaled, no dates). A model that recognized a series from its visible part and knew what happened later (from training data) could in principle encode that knowledge; nothing detects this beyond forbidding it.
- The sandbox (unprivileged user, root-only hidden files, audit hook for network, processes and file opens) runs inside one Python process with the forecaster; Python code can in principle tamper with an audit hook's closure. The hidden data is still unreadable to the forecaster's user, and the next return is never sent before its forecast.
- Starting the graded score at exactly 0 relies on the stored baseline being reproduced bit for bit by the same arch build; the grader stores the baseline instead of recomputing it each time.
- The same author wrote the task, the grader and the sanity solution.
