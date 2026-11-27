# Decisions made while building `arch-msgarch` (unattended)

Each entry: what was decided and why. Spec decisions 1-12 from the request are
written into `instruction.md` verbatim; the entries below fill gaps in them or
cover setup, grading and test design.

## Source and environment

1. **Commit:** latest `main` at build time,
   `d3e858fc1c99932bb6936cbaf0d1b45b136266e5` ("Merge pull request
   #1036 from bashtage/wip-simplify-perf"). Issue #577 is still open. Stored as
   a sha256-checked GitHub archive (no `.git`).
2. **No AGENTS.md / CLAUDE.md / tox / uv in arch.** The only developer
   instructions are the README's `python -m pip install --group dev` and
   `python -m pip install -e . --no-build-isolation`. Both are made to work
   offline: every package of the `dev` group plus arch's runtime dependencies
   is installed from a lock (`requirements.lock.txt`, resolved in the same base
   image with pip 25.3) and `PIP_NO_INDEX=1` is set at run time. Verified with
   the network off (`pip install --group dev` succeeds).
3. **Editable install with the build directory outside `/app`**
   (`-Cbuild-dir=/opt/arch-build`). Python edits take effect immediately
   (verified: an edited module, a new module and a new sub-package are all
   importable without a rebuild). `build-essential` stays in the image so an
   edit to a `.pyx` file is rebuilt by meson-python on the next import.
   `SETUPTOOLS_SCM_PRETEND_VERSION=9.0.1.dev0` is set permanently because
   meson's version script needs git otherwise.
4. **Same pins as the other tasks:** base image digest, Claude Code 2.1.327,
   Codex 0.169.1, Node 22.23.4. numpy 2.5.5, scipy 1.18.1, pandas 3.1.1,
   statsmodels 0.15.0, pytest 9.2.0 from the lock.
5. **Agent limits:** 2-hour agent timeout (as requested), 2 CPUs, 6 GB
   memory (arch's suite plus fitting needs more than the 4 GB used before).

## Spec gaps filled

6. **"arch's existing backcast value"** is taken literally: the backcast arch
   already computes for GARCH, which `fit()` and `fix()` compute from the
   residuals at the mean model's *starting values* (OLS), not at the
   parameters being evaluated. Every regime uses it, with GARCH's pre-sample
   conventions (eps^2 and sigma2 = backcast, asymmetric term = 0.5 x backcast)
   and GARCH's variance bounds. My first oracle used the residuals at the given
   parameters; the reference (which reuses arch's machinery) was right and the
   oracle was fixed. The spec now states this.
7. **Likelihood:** `sum_t ln sum_j Pr(s_t=j|F_{t-1}) f(eps_t|s_t=j)`, with the
   stationary distribution as `Pr(s_1)`. (Starting `s_0` at the stationary
   distribution gives the same `Pr(s_1)`, so there is no ambiguity.)
8. **Densities** are arch's existing `Distribution.loglikelihood` with the
   regime variance; distribution parameters are shared (decision 4).
9. **Results attributes** (`filtered_probabilities`, `smoothed_probabilities`,
   `regime_variances`) exist on both `fit()` and `fix()` results and are `None`
   for other volatility processes. They are always DataFrames (a numpy input
   gets a RangeIndex), so the "data's index" rule has one meaning.
10. **Smoothing** uses the estimation sample only (`F_T`, T = last estimation
    observation).
11. **Ordering in `fix()`:** `fix()` accepts regimes in any order and reports
    ordered `params`; all result quantities use the ordered regimes. A regime
    with persistence >= 1 has infinite unconditional variance (sorted last,
    then by omega).
12. **Constraints:** the persistence constraint uses 0.5 for gamma whatever the
    distribution (decision 6 says so); "< 1" is enforced as "<= 1" like arch's
    GARCH, and the tests allow 1e-8 for SLSQP's feasibility tolerance. Gamma's
    lower bound is 0 (arch's GARCH allows gamma down to -alpha; decision 6 says
    all variance parameters >= 0).
13. **Forecast origins:** the filtered probabilities at origin t use the model's
    distribution and every residual from the first estimation observation
    through t (including data after `last_obs`), and the estimation backcast,
    matching how arch's GARCH forecasts treat the data.
14. **Predictive regime probabilities API:** `forecast.regime_probabilities` is
    a dict `{"r0": DataFrame, ...}`, each DataFrame shaped like `variance`
    (same index, columns `h.1..h.H`), `Pr(s_{t+h}=j|F_t)`. `None` for other
    processes. Chosen to mirror the existing `variance`/`mean` frames.
15. **Simulation forecasts:** each path starts from a regime drawn from the
    filtered probabilities at t; `simulations.residual_variances` holds the
    variance of the path's regime at t+h and the forecast is the mean over
    paths (arch's existing convention for simulation forecasts).
16. **`simulate()`:** columns `data, volatility, errors, regime`; `volatility`
    is `sigma[s_t, t]` (the generating regime's volatility, consistent with
    `eps_t = sigma[s_t,t] z_t`); the first regime (including burn-in) is drawn
    from the stationary distribution; each regime starts at its unconditional
    variance or `initial_value_vol`. Regime draws use the distribution's
    generator so seeded distributions reproduce simulations exactly.
17. **Bootstrap:** `ValueError` whose message mentions bootstrap (the test
    matches "bootstrap", case-insensitively).
18. **ARCHInMean and MAMean** are not in decision 4's list and are not tested;
    the reference forwards MS filtered probabilities in MAMean's forecast too
    but makes no other promise.
19. **"Exactly" for k=1:** likelihood at the same parameters to 1e-12
    relative, analytic forecasts to 1e-10, fitted parameters within 0.05
    standard errors and fitted log-likelihoods within 1e-6 (SLSQP's default
    `ftol`). Stated in the instruction. The reference achieves bit-identical
    results by delegating k=1 to the GARCH code path and GARCH's starting
    values.
20. **Fitting target stated in the spec:** "fit() must find the maximum of the
    likelihood ... at least the best value found by the reference
    implementation minus 0.01". Without it an agent could not know how good
    its optimizer has to be.
21. **The coupling hint was removed.** A first draft of the instruction said
    the exact forecast is not a mixture of per-regime GARCH forecasts. That is
    a hint for one of the required near-misses rather than a requirement, and
    "exact conditional expectation" already pins the math, so it was taken out.

## Tests and oracles

22. **Oracles are independent of the reference's algorithms:** likelihood and
    probabilities by brute-force enumeration of regime paths (k=2, T=10;
    k=3, T=7) and a log-space forward algorithm for long series; analytic
    forecasts by enumerating regime paths over the horizon (the variance
    recursion is linear given the path), which is a different computation from
    the reference's joint-moment recursion; Monte Carlo with 400,000 paths for
    the same forecasts; E[z^2 1{z<0}] for the skewed t by numerical integration
    of arch's existing density. Test data comes from a test-side simulator, not
    from the code under test.
23. **Statistical tolerances** are derived from standard errors: two-sided
    normal bounds at a family-wise level of 1e-4 (Bonferroni over horizons or
    statistics), the Markov-chain variance formula for regime frequencies, and
    0.1% Bonferroni bounds from the reference's robust standard errors for
    parameter recovery. All seeds are fixed, so every test is deterministic.
    Deterministic comparisons use numerical-precision tolerances (1e-9 short,
    1e-8 long series).
24. **Stored reference values** (m3 long-series log-likelihoods, m4 maximized
    log-likelihoods and standard errors) were produced by the reference in the
    task image; each m3 value is also checked against the log-space oracle to
    1e-10 inside the test.
25. **Fitting dataset D was replaced.** The first three-regime design (T=3000)
    hit SLSQP's iteration limit and landed on a degenerate point that beat the
    fit started from the true parameters: a poorly identified likelihood is an
    unfair "reference minus 0.01" target. The replacement (more separated
    regimes, T=4000) reaches the same optimum from the default starting values
    and from the truth. Datasets A, B and C passed that check unchanged.
26. **Tests corrected during authoring (not weakened):** the backcast oracle
    (entry 6); a tie-breaking test whose "tied" values were not exact ties in
    floating point (1 - 0.1 - 0.7 != 0.2), replaced by exactly representable
    values; the LS forecast test now passes future regressor values, which LS
    forecasts require.
27. **Test added after a near-miss survived:** ordering by omega instead of
    the unconditional variance survived the first near-miss pass because every
    ordering test used regimes where both orders agree. A `fix()` test with
    opposite orders was added (`test_order_uses_unconditional_variance_not_omega`).
28. **Hidden suite run 5 times** on the reference with pytest-randomly
    shuffling the order each time: 121/121 passed every time, about 20-25 s.

## Grading

29. **Graded package:** the agent's `arch/` without `arch/tests/` and without
    any `conftest.py`; the pristine ones are used (arch's tests live inside the
    package, unlike the earlier tasks). The tree is installed editable in the
    verifier so the agent's `.pyx` changes, if any, are compiled.
30. **Tamper scan is diff-based:** arch's own `arch/utility/__init__.py`
    mentions pytest (its `test()` helper), so the scan flags only pytest
    mentions that the pristine file does not have.
31. **Regression group = the full original suite** (`pytest -n 2 arch`,
    32,515 tests, about 7.5 min on 2 CPUs) with pytest-randomly disabled. The
    request's "under 10 minutes" applies to the hidden milestone tests (about
    25 s); the verifier timeout is 60 min.
32. **Near-miss grading skips the regression group** (`LHB_SKIP_REGRESSION=1`,
    opt-in, ignored by `test.sh`) so ~30 variants take minutes instead of
    hours; rejections therefore come from milestone tests only (conservative).

## Tooling changes (reusable)

33. `validity/common.py` passes `LHB_SKIP_REGRESSION` through to the verifier
    container when set, and the per-grade timeout is 60 min.
34. `validity/near_miss.py`: the conftest tamper variant no longer assumes a
    top-level `tests/conftest.py`; it also covers a conftest inside the
    package. Behavior for sqlparse-lint and tomlkit-spans is unchanged.

## Reference solution

35. **Size:** 1,202 added (1,114 non-blank) and 23 removed lines in 4 existing core modules
    (`volatility.py`, `base.py`, `mean.py`, `univariate/__init__.py`), no new
    files. This is below the 1,500-line target; it was not padded (a compiled
    filter was considered and rejected: the pure-Python filter fits T=2,500 in
    under a second).

## Near-miss review (random mutants)

36. **First mutant pass: 7 of 8 random mutants survived.** Review:
    - Two were outside MSGARCH: the target `_analytic_forecast` matched every
      volatility class's method of that name (RiskMetrics2006 and a GARCH
      family class), which only the skipped regression group covers.
      `validity/near_miss.py` now accepts `Class.method` targets, and the
      MSGARCH targets use them.
    - One was a real test gap: `simulate()` with gamma terms was never checked
      (a mutant using `shock**3` survived). Added
      `test_simulated_gjr_volatility_recursion`.
    - The rest were equivalent (an identity-permutation shortcut, defensive
      guards, a k=1 shortcut).
37. **Second mutant set (MSGARCH-scoped), reviewed before rerunning:** two
    more real gaps found and closed: a regime with persistence exactly 1 must
    sort last (`test_unit_persistence_sorts_last`), and forecasts with three
    asymmetric lags, where lagged pre-origin asymmetric terms enter
    (`test_analytic_matches_path_enumeration_three_asymmetric_lags`; with o=2
    that code path cannot be reached, so the first o=2 draft could not catch
    the mutant). Three mutants are marked equivalent in `validity.toml` with
    reasons.
38. **Grader fix after the nop run.** With no MSGARCH, the hidden test files
    fail at import, pytest aborted the session before the sentinel ran, and
    the grader reported "sentinel did not fail" as tampering (the score was
    right: 0/6, overall 0; only the tamper label was wrong). Milestone runs now
    pass `--continue-on-collection-errors`, and tampering is reported only when
    the sentinel ran and passed. A sentinel that did not run cannot earn
    credit, since its milestone already fails.
