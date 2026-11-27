# Decisions made while building `vol-forecast` (unattended)

1. **Series.** The daily price series in arch.data at the pinned commit: S&P
   500 and NASDAQ adjusted close (1999-2018), WTI spot (1986-2019) and the VIX
   level (2014-2019). The other arch datasets are monthly or not prices.
   Returns are 100 x log differences; non-positive or missing prices are
   dropped. Four series, 4,911 hidden days in total.
2. **Anonymization.** No dates; each series multiplied by a random factor in
   [0.5, 2]; names `series_a`..`series_d` in random order. `build_data.py`
   (task directory, not in any image) makes the files; the mapping is in
   `tests/hidden/meta.json` (verifier only).
3. **Split.** First 75% of each series visible (`/app/data/*.csv`), the rest
   hidden (`tests/hidden/*.csv`, readable only by root in the verifier).
4. **The hidden period does not exist in the agent image.** arch is installed
   from the pinned source with every `arch/data/*/*.csv.gz` deleted before and
   after installation; the source tree, tarball, pip cache and build directory
   are removed in the same layer; the Dockerfile asserts that no `*.csv.gz`
   under an arch path is left. A leak check (`validity/data_leak_check.py`)
   scans the built image (see the validity card).
5. **Starting forecaster = the baseline**: GARCH(1,1), constant mean, normal
   errors, refitted with arch on the whole history every day. The score of the
   unchanged starting code is exactly 0.
6. **Protocol.** For each series a new process (`/opt/lhb/runner.py`, as user
   nobody, pinned to one CPU, one thread per library) imports forecaster.py and
   receives the visible history; the grader sends each hidden return only after
   receiving the forecast for it, so lookahead is impossible by construction.
7. **Baseline stored, not recomputed.** `tests/hidden/baseline.json` holds the
   baseline's forecasts, produced by the starting forecaster through the same
   protocol in the verifier image. Grading the starting forecaster reproduces
   them exactly (score 0.000, every gate passing).
8. **Loss.** Patton's QLIKE `r2/h - log(r2/h) - 1`, which is 0 for a perfect
   forecast and never negative, so a percentage improvement is meaningful.
   `r2` is floored at `(0.01 x visible standard deviation)^2` because WTI has
   days with zero return (log(0) would be infinite).
9. **Bootstrap.** Moving blocks of 20 days, 2,000 resamples, the same resampled
   days for candidate and baseline, percentile 95% interval.
10. **Compute budget: 1,200 s per complete run** on one CPU, about 33x the
    baseline (36 s), enough for much heavier models than GARCH (for example a
    few model fits per day) while keeping grading under 45 minutes. The
    grader runs everything twice (determinism), so the worst case is 2 x 1,200 s.
11. **Determinism tolerance** relative 1e-9 (two runs in the same image with
    PYTHONHASHSEED=0 and one thread should agree exactly; the tolerance only
    allows for library-level reordering).
12. **No network / no files with hidden data.** The forecaster's user cannot
    read /tests; an audit hook in the child records network use, process
    creation and file opens under /tests, /logs, /root or other processes'
    /proc entries, and any such event fails the gate. matplotlib's one-time
    `fc-list` call (font cache) is the only process allowed; it showed up when
    grading the unchanged starting forecaster. /app is also scanned for
    hidden-period values.
13. **No expert reference** (as requested). Sanity solution: GJR-GARCH(1,1,1)
    with Student's t errors, refitted daily: +2.08% (95% interval 0.35 to
    3.52), so the score moves and the interval is informative.
14. **Score noise.** The score is deterministic for a given forecaster, so
    grading the start against itself gives exactly 0 every time; the
    uncertainty that matters is over hidden days, which the bootstrap interval
    reports. The card shows both.
