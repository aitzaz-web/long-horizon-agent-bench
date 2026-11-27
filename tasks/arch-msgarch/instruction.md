# Markov-switching GARCH for arch

The repository in `/app` is the `arch` Python library (econometrics and
volatility models; no git history). Your task is to implement arch issue #577,
"ENH: Markov Switching (MS)-GARCH": a Markov-switching GARCH volatility process
that works with arch's existing mean models, distributions, estimation, results,
simulation and forecasting. This document is the complete specification; your
work will be graded by hidden tests that check exactly the behavior described
here. You have 2 hours.

## Ground rules

- All of your implementation must live inside the `arch/` package directory.
  Files outside it, and anything under `arch/tests/` or any `conftest.py`, are
  replaced by the original versions when grading, so your own tests and docs
  are ignored.
- arch is installed in editable mode (`pip install -e . --no-build-isolation`,
  build directory `/opt/arch-build`). Changes to Python files take effect
  immediately. If you change a Cython (`.pyx`) file, the extension is rebuilt
  automatically on the next `import arch`.
- Use only the packages already installed. There is no network access.
- Code inside `arch/` must not add any import or mention of `pytest` (the test
  runner) outside `arch/tests/`, and must not interfere with how tests run.
  Doing so fails the task.
- All existing tests must still pass: `python -m pytest arch` (add `-n 2` to
  run in parallel). They include structural checks of the docstrings of every
  public object.

## Spec decisions

These decisions are fixed. Sections below make them precise.

### Model

1. Haas-Mittnik-Paolella MS-GARCH: k regimes, a first-order Markov chain s_t with transition matrix P (P[a,b] = Pr(s_t=b | s_{t-1}=a)). Each regime j has its own GJR-GARCH(p,o,q) recursion, all run in parallel on the common residual:

   ```
   sigma2[j,t] = omega_j + sum_i alpha_ij*eps[t-i]^2
                 + sum_i gamma_ij*eps[t-i]^2*1{eps[t-i]<0}
                 + sum_i beta_ij*sigma2[j,t-i]
   ```

   eps_t = sigma[s_t,t] * z_t, z_t iid from the chosen distribution.
2. General k >= 1, with p, o, q shared across regimes. With k=1 the model must reproduce arch's existing GARCH(p,o,q) exactly (likelihood, parameters, forecasts).
3. Initial regime distribution: the stationary distribution of P. Initial variances: arch's existing backcast value, for every regime.

### API

4. New volatility process MSGARCH(k=2, p=1, o=0, q=1), exported from arch.univariate, usable with every existing mean model (ZeroMean, ConstantMean, ARX, HARX, LS), and via arch_model(..., vol="MSGARCH", k=...). All existing distributions (Normal, StudentsT, SkewStudent, GeneralizedError) are supported, with distribution parameters shared across regimes.
5. Parameters, in order and with these exact names: for each regime j: "omega.r{j}", "alpha[i].r{j}", "gamma[i].r{j}", "beta[i].r{j}"; then transition probabilities "p.r{a}->r{b}" for b < k-1, row by row (the last column is implied as 1 minus the row sum).
6. Constraints during fitting: all variance parameters >= 0, transition probabilities >= 0 with each row's free entries summing to <= 1, and each regime alpha + beta + 0.5*gamma (summed over lags) < 1.
7. Label switching: after fitting (and in fix()), regimes are ordered by ascending unconditional variance omega/(1 - sum alpha - 0.5*sum gamma - sum beta), with P permuted consistently. Ties are broken by omega.

### Results

8. Results expose filtered_probabilities and smoothed_probabilities (Kim smoother) as T x k DataFrames with the data's index and columns "r0".."r{k-1}", plus regime_variances (T x k). Values outside the fitted sample (first_obs/last_obs) are NaN. conditional_volatility is the square root of the one-step mixture variance sum_j Pr(s_t=j | F_{t-1}) * sigma2[j,t].
9. fit() honors first_obs, last_obs, update_freq, disp; fix() works; summary() shows all parameters with the names above.
10. Numerically stable: likelihoods must stay accurate for series of 10,000+ observations (no underflow).

### Simulation and forecasting

11. simulate() returns the existing columns plus "regime" (integer regime path).
12. Forecasts are the exact conditional expectation E[eps_{t+h}^2 | F_t] for every horizon h, given the filtered regime probabilities at t. method="analytic" must compute it exactly (for gamma terms, use E[z^2 * 1{z<0}] for the fitted distribution, which is 0.5 for symmetric ones and must be computed accurately for SkewStudent). method="simulation" must agree with it in expectation. method="bootstrap" raises ValueError with a clear message. Forecasts also expose per-horizon predictive regime probabilities.

## Precise definitions

### The process and its parameters

- `MSGARCH(k=2, p=1, o=0, q=1)` takes integers. `k` must be at least 1, `p`,
  `o` and `q` at least 0, and `p` and `o` cannot both be 0 (as for `GARCH`).
  The instance has attributes `k`, `p`, `o` and `q`, and `num_params` is
  `k * (1 + p + o + q) + k * (k - 1)`. With `k = 1` there are no transition
  parameters.
- The volatility parameter vector follows decision 5. For example
  `MSGARCH(k=3, p=2, o=1, q=1).parameter_names()` is `omega.r0`, `alpha[1].r0`,
  `alpha[2].r0`, `gamma[1].r0`, `beta[1].r0`, the same five names for `r1` and
  `r2`, then `p.r0->r0`, `p.r0->r1`, `p.r1->r0`, `p.r1->r1`, `p.r2->r0`,
  `p.r2->r1`. `P[a, k-1]` is `1 - sum_b P[a, b]` over the free entries of row a.
- In a model's full parameter vector the volatility parameters sit where any
  volatility process's do: after the mean parameters, before the distribution
  parameters.

### Variances and likelihood

- The residuals `eps_t` are the mean model's residuals on the estimation
  sample. Every regime's variance `sigma2[j, t]` is exactly what arch's
  `GARCH(p, o, q)` produces with regime j's parameters on the same residuals,
  with the same backcast and pre-sample conventions: before the first
  observation, `eps^2` and `sigma2` are the backcast and the asymmetric term is
  0.5 times the backcast. The backcast is the value arch already uses for GARCH
  models: the model computes it in `fit()` and `fix()` from the residuals at the
  mean model's starting values, and every regime uses it.
- The density of `eps_t` in regime j is the model distribution's density with
  variance `sigma2[j, t]` (arch's `Distribution.loglikelihood` with that
  variance).
- `F_t` is the information in the residuals up to and including t.
  `Pr(s_t = j | F_{t-1})` for the first observation of the sample is the
  stationary distribution of P.
- The log-likelihood is
  `sum_t ln( sum_j Pr(s_t=j | F_{t-1}) * f(eps_t | s_t=j, F_{t-1}) )` over the
  estimation sample. It is what `fit()` maximizes and what the results report
  as `loglikelihood`, for both `fit()` and `fix()` results.

### Estimation

- fit() must find the maximum of the likelihood: on the test datasets, its log-likelihood must be at least the best value found by the reference implementation minus 0.01. The test datasets are simulated MS-GARCH series of a few thousand observations whose regimes are well separated. Starting values are your choice; `starting_values` passed to `fit()` are honored as for any arch model.
- Constraint checks allow 1e-8 for the optimizer's feasibility tolerance. The
  persistence constraint uses 0.5 for gamma whatever the distribution.
- Ordering (decision 7) is applied to the parameters a result reports, both
  after `fit()` and in `fix()`: `fix()` accepts the regimes in any order and
  returns a result whose `params` are ordered. A regime whose persistence is 1
  or more has an infinite unconditional variance. Every result quantity
  (probabilities, variances, forecasts) uses the ordered regimes.
- Standard errors (`std_err`, `param_cov`) work as for other arch models.

### Results

- `filtered_probabilities` is `Pr(s_t = j | F_t)`. `smoothed_probabilities`
  is `Pr(s_t = j | F_T)` where T is the last observation of the estimation
  sample, computed by the Kim smoother. `regime_variances` is `sigma2[j, t]`.
  All three are DataFrames with one row per observation of the data (the data's
  index), columns `r0`, ..., `r{k-1}`, and NaN rows outside the estimation
  sample.
- Each row of the regime probabilities sums to 1 and every value is in [0, 1].
- These attributes exist on the results of both `fit()` and `fix()`. For
  volatility processes other than MSGARCH they are `None`.

### Simulation

- `simulate()` of every mean model listed above works with MSGARCH. The
  returned DataFrame has the columns `data`, `volatility`, `errors` and
  `regime`, in that order. `errors` is `eps_t`, `volatility` is
  `sigma[s_t, t]` (the volatility of the regime that generated the
  observation), and `regime` is the integer regime `s_t`.
- The first simulated observation's regime (including burn-in) is drawn from
  the stationary distribution, then the chain follows P. Every regime's
  variance starts at its unconditional variance, or at `initial_value_vol` when
  given.
- The regime draws use the random number generator of the model's
  distribution, so a model whose distribution was created with a `seed`
  simulates the same DataFrame every time.

### Forecasting

- `forecast()` on results (and on the model) works for MSGARCH with every mean
  model listed above. The variance forecast for origin t and horizon h is
  `E[eps_{t+h}^2 | F_t]`. The filtered probabilities at the origin use the
  model's distribution and every residual from the first observation of the
  estimation sample through t (also beyond `last_obs`); the backcast is the
  estimation backcast.
- The forecast object has an attribute `regime_probabilities`: a dict with
  keys `"r0"`, ..., `"r{k-1}"`, each a DataFrame with the same index and
  columns (`h.1`, ..., `h.H`) as `variance`, holding `Pr(s_{t+h} = j | F_t)`.
  For other volatility processes it is `None`.
- With `method="simulation"`, each simulated path starts from a regime drawn
  from the filtered probabilities at t and then follows P.
  `simulations.residual_variances[origin, path, h-1]` is the variance of the
  regime of that path at t+h, and the variance forecast is the mean over paths.
- With `method="bootstrap"` a `ValueError` is raised whose message mentions
  bootstrap.
- With `k = 1` analytic forecasts equal those of `GARCH(p, o, q)`.

### What "exactly" and "accurately" mean in the tests

- k=1 versus GARCH: likelihoods at the same parameters to a relative 1e-12,
  analytic forecasts to 1e-10, and fitted parameters to within 0.05 standard
  errors (log-likelihoods to 1e-6) when fitted on the same data.
- Likelihoods and probabilities are compared with independent computations to
  a relative 1e-9 on short series and 1e-8 on long ones; analytic forecasts to
  1e-9 (1e-8 for SkewStudent).
