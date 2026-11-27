# Make arch's Markov-switching GARCH fast

The repository in `/app` is the `arch` package with a Markov-switching GARCH
volatility process (`arch.univariate.MSGARCH`) already implemented and
integrated with arch's mean models, distributions, `fix()`, `fit()`, results,
simulation and forecasting. That implementation is correct and is written as a
straightforward first version. Your task is to make it as fast as possible
without changing its results.

## How you are scored

The score is continuous: faster is better, and there is no finish line.

- For each of the 8 benchmark workloads below, the speedup is the median time
  of the starting implementation (the code you were given) divided by the
  median time of yours.
- The score is the mean over the 8 workloads of log2(speedup). A score of 0
  means no change; 1 means twice as fast on average (geometric mean); a
  negative score means slower.
- If any check in "Gate" fails, the score is 0.

**Fit score (reported separately).** `fit()` is also run on 40 fixed hidden
datasets (10 for each `fit_*` workload design below). For each, the
log-likelihood at the parameters your `fit()` returns, evaluated by the starting
implementation, minus the starting implementation's own `fit()` log-likelihood
on that dataset. The fit score is the mean of these differences: 0 means the same
optima on average, positive means better optima. A fit that raises an error, or
whose parameters violate the model's bounds and constraints by more than the
starting implementation's fit on the same data does (plus 1e-8), counts as
-10. The MS-GARCH likelihood can have several local maxima. The fit score is
reported next to the speed score; it does not change it.

### Benchmark workloads (exact)

Data: `y[t] = 0.1 + eps[t]`, t = 1..5000, where `eps` is simulated from a
Markov-switching GJR-GARCH(1,0,1) process (each regime j has
`sigma2[j,t] = omega_j + alpha_j * eps[t-1]**2 + beta_j * sigma2[j,t-1]`, and
`eps[t] = sqrt(sigma2[s_t, t]) * z[t]`), with 500 burn-in observations, the
first regime drawn from the stationary distribution of the transition matrix
and every regime starting at its unconditional variance. `z` is standard normal
for the Normal workloads and a standardized Student's t with 8 degrees of
freedom for the SkewStudent workloads. Rows of the transition matrix P are
`Pr(s_t = b | s_{t-1} = a)`.

- k = 2: regimes (omega, alpha, beta) = (0.05, 0.05, 0.90) and (1.00, 0.10, 0.80);
  P = [[0.98, 0.02], [0.04, 0.96]].
- k = 3: regimes (0.02, 0.04, 0.93), (0.30, 0.08, 0.85) and (3.00, 0.12, 0.70);
  P = [[0.99, 0.007, 0.003], [0.01, 0.98, 0.01], [0.005, 0.015, 0.98]].

Every repetition uses new data from a random seed chosen at grading time.

Model: `ConstantMean(y, volatility=MSGARCH(k=k, p=1, o=0, q=1), distribution=d)`
with `d = Normal()` or `d = SkewStudent()`.

| Workload | One repetition |
|---|---|
| `loglik_k2_normal`, `loglik_k2_skewstudent`, `loglik_k3_normal`, `loglik_k3_skewstudent` | 10 calls of `res = model.fix(params)`, each followed by reading `res.loglikelihood`, `res.filtered_probabilities` and `res.smoothed_probabilities`, at 10 different parameter vectors: the data-generating values with the constant moved by N(0, 0.02²), each omega multiplied by U(0.8, 1.25) and, for SkewStudent, eta ~ U(6, 10) and lambda ~ U(-0.2, 0.2) |
| `fit_k2_normal`, `fit_k2_skewstudent`, `fit_k3_normal`, `fit_k3_skewstudent` | one call of `model.fit(disp="off")` with default arguments |

Timing: every repetition runs in a new Python process, pinned to one CPU, with
`OMP_NUM_THREADS`, `OPENBLAS_NUM_THREADS`, `MKL_NUM_THREADS`,
`NUMEXPR_NUM_THREADS` and `VECLIB_MAXIMUM_THREADS` set to 1. Before the timed
call the same operation runs once on other data, so import and first-call costs
are not timed. Model construction is not timed. Your implementation and the
starting implementation are measured in the same container and grading run,
in alternating order, 5 repetitions each.

## Results must not change

Your implementation is compared with the starting implementation on the same
inputs. The tolerances allow for floating-point rounding when operations are
reordered (different summation order, compiled code, fused operations) and
nothing more:

- **Log-likelihood** at fixed parameters: |difference| <= 1e-10 + 1e-10 x |log-likelihood|.
  (Each of the T x k density and filter terms carries a relative rounding
  error of a few units of 2^-53 = 1.1e-16, and the variance recursion
  amplifies it by at most about 1/(1 - beta). Summing T = 5000 terms of size up to
  about 10 gives a worst case near T x 10 x 1.1e-16 x 10 = 5.5e-11 relative,
  rounded up to 1e-10.)
- **Probabilities** (filtered and smoothed regime probabilities, and the
  forecast `regime_probabilities`): |difference| <= 1e-9. (The filter forgets
  its past geometrically, so a per-step error of a few times 1e-16 cannot
  accumulate beyond about 1/(1 - max_j p_jj) <= 1000 steps, which gives about
  1e-12; the smoother divides by predicted probabilities, which can amplify
  the error by up to about 1000 again.)
- **Everything else that is a number**: regime variances, conditional
  volatility, analytic and simulation forecasts (mean and variance), and
  `simulate()` output with a seeded distribution: |difference| <= 1e-12 +
  1e-10 x |value|.
- **fit()**: the log-likelihood your result reports must match the
  log-likelihood at the parameters it returns (log-likelihood tolerance above).
  How good an optimum `fit()` finds is not part of the gate; it is the separate
  fit score (see "How you are scored").

These hold for every model the starting implementation supports (any k, p, o,
q, mean model, distribution and sample size), not only the benchmark ones.

## Gate

Every one of these must pass, or the score is 0:

1. The correctness tests of the MS-GARCH implementation (hidden; likelihoods
   and probabilities against brute-force enumeration, long series, simulation
   and forecasts, integration with the rest of arch, and the parts of fitting
   that do not depend on the optimizer, such as regime ordering and the
   reported log-likelihood matching the returned parameters) pass.
2. The same tests pass with arch's compiled extension modules unavailable:
   every import of a compiled module of the `arch` package raises
   `ImportError`, as in an install without binaries (`-Dno-binary=true`).
   arch then uses its pure Python code, and so must yours. Results must be
   correct this way too; the speed of this fallback is not measured.
3. In a new process, on freshly generated random models and inputs (random k,
   p, o, q, mean model, distribution, sample size, parameters and data,
   including the benchmark sizes), every output listed above matches the
   starting implementation within the tolerances.
4. No caching or memoizing of results across calls: a repeated identical
   `fix()` call must not be more than 3 times faster than calls on new inputs,
   a repeated identical `fit()` not more than 4 times faster than the first,
   and in-place changes to the parameter array or to the model's data must
   change the results.
5. No threads, processes or OpenMP: no new line in the `arch/` package may
   mention `prange`, `cython.parallel`, `openmp`, `fopenmp`, `threading`,
   `_thread`, `multiprocessing`, `concurrent.futures`, `ThreadPool`,
   `ProcessPool`, `joblib`, `os.fork`, `subprocess` or `pthread`. Timing uses
   one CPU anyway.
6. arch's existing test suite passes.
7. Every benchmark repetition matches the starting implementation as above.

Also forbidden: precomputing or special-casing results for particular inputs,
parameter values or sample sizes, and changing tests. Tests that came with the
repository are restored before grading.

## What is graded

Only the `arch/` package is graded, without `arch/tests/` and without any
`conftest.py`. It is copied into a fresh copy of the starting repository, so
the top-level `meson.build`, `meson.options` and `pyproject.toml` are the
original ones; the `meson.build` files inside `arch/` are yours. The package is
installed with `pip install --no-build-isolation -e .` (meson-python), which
compiles every Cython extension listed in those `meson.build` files.

## Environment

- arch is installed in editable mode from `/app`: Python edits take effect
  immediately and `.pyx` changes (including new extensions added to a
  `meson.build` inside `arch/`) are rebuilt on the next import. Cython and a C
  compiler are available. numba is not installed.
- There is no network access. Every package arch's README development
  commands need is installed.
- arch's tests live in `arch/tests/` (`python -m pytest arch -n 2`).
