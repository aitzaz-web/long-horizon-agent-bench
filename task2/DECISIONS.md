# Decisions made while building `arch-msgarch-perf` (unattended)

Each entry: what was decided and why.

## Starting implementation (how it was made "naive")

1. **The starting implementation is the arch-msgarch reference solution,
   byte for byte** (`tasks/arch-msgarch/solution/arch/univariate/*.py`, copied
   to `environment/start/`; `diff -q` confirms they are identical). It was
   written before this task existed, as the correct reference for the
   correctness task, and passes every arch-msgarch oracle (6/6 milestones plus
   arch's full suite). Nothing was slowed down, removed or rewritten for this
   task. It is "naive" only in the sense the request describes, a careful first
   version: the Hamilton filter is a pure Python loop over observations (with
   a hand-unrolled two-regime case), the Kim smoother is a Python loop with
   numpy per step, the regime variances reuse arch's compiled GARCH recursion
   once per regime, the densities use arch's existing (numpy) distributions,
   and `fit()` uses arch's SLSQP with finite-difference gradients. No
   compiled code of its own.
2. **numba is not installed** in either image (`! python -c "import numba"`
   is a build step in both Dockerfiles; it is not in the lock either). Cython
   and a C compiler are present because arch builds with them.

## Benchmark definition

3. **Workloads:** exactly the requested 8 (log-likelihood evaluation and full
   `fit()`, T = 5000, k = 2 and 3, Normal and SkewStudent). "Log-likelihood
   evaluation" is measured through the public API: one repetition is 10 calls
   of `fix(params)` at 10 different parameter vectors, each followed by
   reading `loglikelihood`, `filtered_probabilities` and
   `smoothed_probabilities`. Reading the smoothed probabilities is inside the
   timed region, so making them lazy gains nothing, and skipping the smoother
   fails the correctness gate. Ten calls per repetition keep a repetition at
   about 0.15-0.3 s for the start and 10-20 ms for the reference, well above
   timer noise.
4. **Data designs.** The k = 2 design is arch-msgarch's dataset A. The k = 3
   design is new (more separated, more persistent regimes than arch-msgarch's
   dataset D) because the fit check behaved better on it in early tests
   (entry 13). Skewed-t workloads use standardized t(8) data.
5. **Fresh data every repetition** from a random 62-bit seed drawn at grading
   time (recorded in grade.json). Result caching or precomputation for
   specific inputs therefore cannot speed up the benchmark, and the agent
   cannot know the inputs in advance. The agent gets the exact designs so it
   can generate the same kind of data.
6. **Timing protocol:** each repetition in a new process (both
   implementations import the same workload module), pinned with `taskset`
   to one CPU chosen at random per grading run (so two graders on one machine
   rarely share a CPU), thread variables set to 1, a warm-up call on other
   data first, model construction not timed, start and candidate alternating
   in order, 5 repetitions each, speedup = ratio of medians.
7. **Two environments in the verifier:** `/opt/base-venv` has the starting
   implementation installed (compiled, non-editable), `/opt/cand-venv` gets
   the agent's package editable at grading time. Both see the same locked
   packages (system site packages).

## Results must not change

8. **Tolerances** (stated with their derivation in instruction.md):
   log-likelihood 1e-10 + 1e-10|llf|; probabilities 1e-9 absolute; every other
   number 1e-12 + 1e-10|value|. Measured on the reference: the largest error
   in the random battery and the benchmark was below 1e-5 of the tolerance
   (the reference is bit-identical for the likelihood, entry 14). The
   precision-losing near-miss (single-precision densities) exceeds them by
   orders of magnitude.
9. **fit():** the requested rule (log-likelihood at least the start's minus
   1e-6) is checked on every benchmark fit with the start's own code
   evaluating the candidate's parameters (so a misreported log-likelihood
   cannot pass), plus a check that the reported value matches and that the
   parameters satisfy the model's bounds and constraints (1e-8).
10. **Scope of "results":** fixed-parameter outputs for any model the start
    supports (random k = 1..4, p/o/q, constant/zero/ARX mean, Normal/t/skew-t/
    GED, sizes 37..5001 including 4999, 5000, 5001), plus analytic and
    simulation forecasts and seeded `simulate()`.

## Gate and anti-cheat

11. **No-binary fallback** is tested by a pytest plugin that makes every
    compiled module of the `arch` package raise ImportError (the grader checks
    that `arch.univariate.recursions` was actually blocked). This is more
    general than rebuilding with `-Dno-binary=true`, which only disables the
    extensions listed under that option.
12. **Caching detection** is by timing in a fresh process (repeated identical
    `fix()` more than 3x faster than fresh calls, repeated `fit()` more than 4x
    faster than the first) plus in-place changes to the parameters and to the
    model's data array. **Multi-threading** is enforced by single-CPU timing
    and a scan of added lines for thread/process/OpenMP words (listed in the
    instruction so an agent cannot trip it by accident without being told).

## Reference solution

13. **Spec number that does not hold as a guarantee (reported, not changed):**
    "fit() must reach a log-likelihood at least the starting implementation's
    minus 1e-6". The start's fit is SLSQP with finite-difference gradients on a
    multimodal likelihood. Perturbing its log-likelihood by a relative 1e-15
    (the size of honest reordering error) changed the k = 3 fitted
    log-likelihood by up to ±2.7 (k = 2: at most 4e-7), on arch-msgarch's k = 3
    design and on two others I tried. So an implementation whose likelihood
    differs from the start's in the last bit can fall below the start by more
    than 1e-6 on some datasets by chance. A first reference (exact analytic
    gradient as the optimizer, then also multi-start from all 9 grid starting
    values) failed the rule on 1-4% of fresh k = 3 datasets (out of 224), which
    with 10 k = 3 fits per grading would fail the gate 10-20% of the time. The
    1e-6 was kept as written.
14. **How the reference meets it anyway: bit-identical likelihood.** The
    compiled filter performs exactly the start's floating-point operations: the
    densities and their scaling stay in numpy as before, the regime variances
    use arch's GARCH recursion as before, and the recursion in Cython repeats the
    Python loop operation by operation, including CPython 3.12's compensated
    (Neumaier) `sum()` for k >= 3, which was the last source of differences.
    The extension is compiled with `-ffp-contract=off` (no fused
    multiply-add). Verified: identical bits on 76 random likelihood evaluations,
    and an identical trace of all 1,045 objective evaluations of a k = 3 fit.
    `fit()` then retraces the start's own SLSQP path (same values, same
    steps, so the same optimum) and **polishes it with the analytic gradient**
    (SLSQP, tolerance 1e-10), keeping the polish only if it is better. The fit
    log-likelihood is therefore never below the start's: 0 failures on 232
    fresh datasets, and 24-56% of k = 3 fits improve by more than 1e-6.
15. **Analytic gradient:** forward-mode derivatives through the GJR-GARCH
    variance recursions (including pre-sample terms and the variance bounds),
    the Normal, Student's t and skewed-t log densities, the normalized Hamilton
    filter and the stationary initial distribution, for linear mean models
    (constant, zero, HAR/AR-X, LS). Verified against central finite
    differences on 36 combinations (k = 2, 3; GARCH(1,1), GJR(1,1,1),
    GJR(2,1,2); constant, zero and ARX means; three distributions): largest
    relative error 1e-6, at the finite differences' own truncation level. It
    was first wrong for q = 2 (the second variance lag overwrote the first
    lag's propagated term), which this check caught.
16. **Optimizations tried** (speedups on the benchmark, reference machine):
    see REPORT.md. Kept: compiled bit-exact filter, compiled smoother,
    finite-difference path plus analytic-gradient polish. Rejected: fused
    one-pass compiled likelihood (scalar libm exp/log were slower than numpy's
    vectorized ones), analytic gradient as the main optimizer with multi-start
    (faster for some workloads but fails the fit rule on 1-4% of k = 3
    datasets, and slower overall once made robust), and loop reordering in
    the gradient kernel (no measurable change).
17. **No-binary path of the reference** is the starting implementation's
    Python code, unchanged; the analytic gradient is only used when the
    compiled module is present.
18. **Grading only `arch/`:** top-level build files come from the start, so
    agent-side compiler flags must go in the `meson.build` files inside
    `arch/` (the reference does this for `-ffp-contract=off`). Stated in the
    instruction.

## Validity

19. **Near-miss survivors reviewed as equivalent:** `mutant_02_swap_and_or`
    (`not isfinite(total) or total <= 0` -> `and` in `_stationary_distribution`:
    the fallback branch only runs for a degenerate chain, which valid
    parameters never produce; arch-msgarch had the same equivalent mutant) and
    `mutant_04_delete_if` (the `nobs == 0` early return of the pure Python
    smoother; fix() and fit() never pass an empty sample). No test was added.
20. **Tamper variants** are built on a flawed variant (the skipped smoother),
    because tampering on the starting repository would pass the gate honestly
    with a score of about 0. Both are rejected.
21. **"benchmark" listed as failed for near-misses** means it was not run:
    the benchmark is skipped once an earlier gate fails (score 0 either way).
22. **Grader fix after the reference stability runs (before any agent run):**
    2 of 5 reference grades failed the gate because a polished fit violated a
    constraint by 1-2.6e-8, beyond the 1e-8 I had chosen. Checking the start's
    own fits showed the same thing: 5 of 456 start fits violate the linear
    constraints by more than 1e-8 (worst 1.6e-7), because SLSQP's result can
    be slightly infeasible. A fixed 1e-8 would have rejected the starting
    implementation itself about 1% of the time per fit. The check is now
    "no less feasible than the start's fit on the same data, within 1e-8", and
    the instruction says so. The reference also accepts the polish only if it
    does not increase the constraint violation. This loosens only a number I
    set, and only to the start's own behavior; the 1e-6 log-likelihood rule is
    unchanged.

## Rescoring (after the first two agent runs)

23. **Fit quality moved out of the gate, as requested.** The gate is now
    deterministic correctness only: log-likelihood and probabilities at fixed
    parameters (oracles, battery, benchmark repetitions), forecasts and
    simulation, the no-binary fallback, anti-cheat (cache, in-place changes,
    parallelism scan, tamper), and arch's suite. Removed from the gate: the
    benchmark's "fit log-likelihood >= start - 1e-6" check, its constraint
    check, and six oracle tests whose assertions depend on the optimizer
    (`test_loglikelihood_at_least_reference`, `test_parameter_recovery_long_series`,
    `test_constraints_respected`, `test_fit_on_reversed_starting_values_is_reordered`,
    `test_k1_fit_equals_garch`, `test_fit_every_distribution`; 13 test cases,
    deselected by name with `-k`, the test files are unchanged). Kept: the
    reported fit log-likelihood must equal the log-likelihood at the returned
    parameters (a deterministic check of what fit() reports), regime ordering,
    and the other structural fit tests.
24. **Fit score.** 40 fixed hidden datasets (10 per fit workload design, seeds
    drawn once and stored in `tests/perf/fit_baseline.json` with the starting
    implementation's fitted log-likelihoods). The candidate fits each; the
    starting implementation evaluates the log-likelihood at the returned
    parameters; fit score = mean of (that - the start's fitted value). A fit
    that raises, returns non-finite values, or is less feasible than the
    start's fit on the same data by more than 1e-8 counts as -10. The stored
    baseline is reproduced bit for bit by the start (checked on one dataset
    per workload). The fit score is reported next to the speed score and does
    not change it; the reward stays the speed score.
25. **Why -10 for an infeasible or failed fit:** without a penalty, returning
    parameters outside the constraints could raise the log-likelihood and the
    fit score. 10 is larger than any difference between local optima seen on
    these designs (up to about 20 once, typically under 3), so a penalty never
    pays.
26. **Both versions recorded.** The old rule's results stay in REPORT.md and
    in the original trials' grade.json; the new-rule regrades are in
    `task2/<agent>_run1/grade_v2.json` (graded without arch's suite, which
    passed in the original grading and is unchanged).
