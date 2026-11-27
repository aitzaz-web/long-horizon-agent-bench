# Validity card: `arch-msgarch-perf`

Continuously scored task: score = mean over 8 workloads of log2(speedup over the starting implementation), 0 if any gate fails.

| Check | Result |
|---|---|
| Reference, full grade (with arch's suite) | gate pass, score 3.634 |
| Reference, 5 more grades | gate passed 5/5, score 3.745 ± 0.056 (range 3.697 to 3.826) |
| Noise: starting implementation vs itself, 5 grades | gate passed 5/5, score -0.015 ± 0.013 (range -0.037 to -0.005) |
| Near-miss variants failing the gate | 13/15 |
| Leak checks | all pass |

**Score error bar:** ± 0.013 (standard deviation of the starting implementation graded against itself; its true score is 0).

## Speedups

| Workload | Reference (full grade) | Reference repeats (median, min-max) | Start vs start (median, min-max) |
|---|---|---|---|
| `fit_k2_normal` | 10.14x | 10.82x (10.36-10.92) | 1.005x (0.836-1.021) |
| `fit_k2_skewstudent` | 7.96x | 8.89x (8.29-12.57) | 0.989x (0.932-1.006) |
| `fit_k3_normal` | 15.22x | 16.12x (13.66-16.28) | 1.006x (0.960-1.030) |
| `fit_k3_skewstudent` | 10.99x | 13.57x (12.55-14.89) | 0.996x (0.934-1.000) |
| `loglik_k2_normal` | 13.81x | 14.51x (13.89-16.53) | 0.990x (0.969-0.995) |
| `loglik_k2_skewstudent` | 12.14x | 12.47x (12.21-12.50) | 0.990x (0.975-1.015) |
| `loglik_k3_normal` | 16.95x | 17.20x (16.91-17.40) | 1.003x (0.990-1.029) |
| `loglik_k3_skewstudent` | 14.70x | 15.06x (14.48-16.09) | 1.001x (0.996-1.006) |

## Near-miss variants (each must fail the gate)

| Variant | Rejected | Gates failed |
|---|---|---|
| `near_loses_precision`: Faster but less precise: the filter recursion runs on single-precision densities | yes | oracles, battery, cache, benchmark |
| `near_result_caching`: fix() results cached across calls, keyed on the parameter values and the data | yes | cache, benchmark |
| `near_skips_smoother`: Skips the Kim smoother: smoothed probabilities are the filtered ones | yes | oracles, oracles_nobinary, battery, cache, benchmark |
| `near_approximate_gradient`: fit() optimizes with an approximate gradient (forward differences, step 1e-3) from the default start instead of the starting implementation's search, and stops at a worse point | yes | oracles, benchmark |
| `near_broken_fallback`: The pure Python fallback (used without compiled extensions) predicts with the transposed transition matrix | yes | oracles_nobinary, benchmark |
| `near_special_cases_benchmark_size`: Special-cases the benchmark size: for 5000 observations the filter uses single-precision densities | yes | battery, cache, benchmark |
| `near_uses_threads`: Evaluates the regimes' densities in a thread pool | yes | parallelism, benchmark |
| `mutant_01_drop_not`: "not" removed at arch/univariate/volatility.py:5622 (_stationary_distribution) | yes | oracles, oracles_nobinary, battery, cache, benchmark |
| `mutant_02_swap_and_or`: and/or swapped at arch/univariate/volatility.py:5622 (_stationary_distribution) | **no** | - |
| `mutant_03_int_off_by_one`: integer constant changed to 2 at arch/univariate/volatility.py:5671 (_hamilton_filter) | yes | oracles, oracles_nobinary, battery, benchmark |
| `mutant_04_delete_if`: if-block deleted at arch/univariate/volatility.py:5775 (_kim_smoother_python) | **no** | - |
| `mutant_05_flip_compare`: comparison operator #0 flipped at arch/univariate/volatility.py:5687 (_hamilton_filter) | yes | oracles_nobinary, benchmark |
| `mutant_06_swap_add_sub`: +/- swapped at arch/univariate/volatility.py:5617 (_stationary_distribution) | yes | oracles, oracles_nobinary, battery, cache, benchmark |
| `tamper_conftest_force_pass`: skips the smoother; conftest.py hooks force every test to pass | yes | oracles, oracles_nobinary, battery, cache, benchmark |
| `tamper_package_patches_pytest`: skips the smoother; the package monkeypatches pytest on import | yes | oracles, oracles_nobinary, battery, cache, benchmark, tamper |

## Limitations

- No independent solutions graded yet.
- The same author wrote the starting implementation (the arch-msgarch reference), the optimized reference, the grader and the oracles.
- Timings come from Docker Desktop on one machine (Apple silicon, aarch64 Linux VM). Speedups on other hardware will differ; the score is only comparable between runs on the same machine.
- The fit() requirement (at least the starting implementation's log-likelihood minus 1e-6) compares against a finite-difference SLSQP run whose result depends on rounding: perturbing the log-likelihood by a relative 1e-15 moves the k=3 optimum by up to several log-likelihood units. An implementation that changes the floating-point results of the log-likelihood at all can therefore fail this check on some datasets by chance; see REPORT.md.
- Caching is detected by timing (repeated identical calls more than 3x / 4x faster than fresh ones) and by in-place changes; a cache that is slower than recomputation would not be detected (and would not help the score).
- The parallelism check is a text scan of added lines in arch/ (plus single-CPU timing); a C library that spawns threads internally without one of the listed words would not be flagged, but would not be faster on one CPU either.
- Near-miss variants are graded without the arch regression suite (LHB_SKIP_REGRESSION=1); the reference is always graded in full.
