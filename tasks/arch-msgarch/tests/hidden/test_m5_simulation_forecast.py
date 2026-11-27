"""Milestone 5: simulation and forecasting.

Oracles: exact forecasts by enumerating regime paths over the horizon, large
Monte Carlo estimates with bounds computed from their standard errors (fixed
seeds), arch's existing GARCH forecasts for k=1, and numerical integration of
E[z^2 1{z<0}] for the skewed Student's t.
"""

import numpy as np
import pandas as pd
import pytest

import _msoracle as O
from arch.univariate import (
    GARCH,
    MSGARCH,
    ConstantMean,
    Normal,
    SkewStudent,
    StudentsT,
    ZeroMean,
)

ALPHA = 1e-4  # family-wise two-sided level of every statistical comparison

REG = [[0.05, 0.05, 0.90], [1.50, 0.30, 0.60]]
P = [[0.97, 0.03], [0.10, 0.90]]
REG_GJR = [[0.05, 0.02, 0.06, 0.90], [1.00, 0.05, 0.40, 0.55]]
REG_HI = [[0.05, 0.03, 0.02, 0.50, 0.40], [1.00, 0.20, 0.05, 0.40, 0.20]]
REG3 = [[0.05, 0.05, 0.90], [0.40, 0.15, 0.75], [2.00, 0.30, 0.50]]
P3 = [[0.93, 0.05, 0.02], [0.08, 0.86, 0.06], [0.05, 0.15, 0.80]]


def model_and_info(seed, nobs, regimes, trans, p, o, q, dist="normal", dp=(), end_shock=None):
    k = len(regimes)
    eps, _ = O.simulate(seed, nobs, regimes, trans, p, o, q)
    if end_shock is not None:
        eps = eps.copy()
        eps[-1] = end_shock
    vp = O.pack(regimes, trans)
    d = {"normal": Normal, "t": StudentsT, "skewt": SkewStudent}[dist]()
    am = ZeroMean(eps, volatility=MSGARCH(k=k, p=p, o=o, q=q), distribution=d)
    res = am.fix(np.concatenate([vp, dp]))
    info = O.model_inference(eps, vp, k, p, o, q, dist, dp)
    return eps, res, info


def h_columns(horizon):
    return [f"h.{h}" for h in range(1, horizon + 1)]


# ---------------------------------------------------------------- analytic
def test_analytic_matches_path_enumeration_garch11():
    """Spec: Forecasts are the exact conditional expectation E[eps_{t+h}^2 | F_t] for every horizon h, given the filtered regime probabilities at t."""
    eps, res, info = model_and_info(51, 800, REG, P, 1, 0, 1, end_shock=-3.0)
    fc = res.forecast(horizon=8, method="analytic")
    expected = O.path_forecast(eps, info, 1, 0, 1, 8, 0.5)
    np.testing.assert_allclose(fc.variance.iloc[-1].to_numpy(), expected, rtol=1e-9)


def test_analytic_matches_path_enumeration_gjr():
    """Spec: method="analytic" must compute it exactly (for gamma terms, use E[z^2 * 1{z<0}] for the fitted distribution, which is 0.5 for symmetric ones"""
    eps, res, info = model_and_info(52, 800, REG_GJR, P, 1, 1, 1, end_shock=-2.5)
    fc = res.forecast(horizon=7)
    expected = O.path_forecast(eps, info, 1, 1, 1, 7, 0.5)
    np.testing.assert_allclose(fc.variance.iloc[-1].to_numpy(), expected, rtol=1e-9)


def test_analytic_matches_path_enumeration_higher_lags():
    """Spec: Forecasts are the exact conditional expectation E[eps_{t+h}^2 | F_t] for every horizon h"""
    eps, res, info = model_and_info(53, 800, REG_HI, P, 2, 0, 2, end_shock=2.0)
    fc = res.forecast(horizon=7)
    expected = O.path_forecast(eps, info, 2, 0, 2, 7, 0.5)
    np.testing.assert_allclose(fc.variance.iloc[-1].to_numpy(), expected, rtol=1e-9)


def test_analytic_matches_path_enumeration_three_asymmetric_lags():
    """Spec: Forecasts are the exact conditional expectation E[eps_{t+h}^2 | F_t] for every horizon h"""
    p, o, q = 1, 3, 1
    reg = [[0.05, 0.02, 0.04, 0.03, 0.02, 0.85], [0.80, 0.05, 0.15, 0.10, 0.08, 0.55]]
    eps, _ = O.simulate(65, 800, reg, P, p, o, q)
    eps = eps.copy()
    # Negative shocks at the end keep every asymmetric lag active.
    eps[-3:] = [-1.5, -2.0, -2.5]
    vp = O.pack(reg, P)
    res = ZeroMean(eps, volatility=MSGARCH(k=2, p=p, o=o, q=q)).fix(vp)
    info = O.model_inference(eps, vp, 2, p, o, q)
    fc = res.forecast(horizon=6)
    expected = O.path_forecast(eps, info, p, o, q, 6, 0.5)
    np.testing.assert_allclose(fc.variance.iloc[-1].to_numpy(), expected, rtol=1e-9)


def test_analytic_matches_path_enumeration_k3():
    """Spec: Forecasts are the exact conditional expectation E[eps_{t+h}^2 | F_t] for every horizon h, given the filtered regime probabilities at t."""
    eps, res, info = model_and_info(54, 800, REG3, P3, 1, 0, 1, end_shock=1.5)
    fc = res.forecast(horizon=5)
    expected = O.path_forecast(eps, info, 1, 0, 1, 5, 0.5)
    np.testing.assert_allclose(fc.variance.iloc[-1].to_numpy(), expected, rtol=1e-9)


def test_skewstudent_gamma_expectation():
    """Spec: must be computed accurately for SkewStudent"""
    dp = [6.0, -0.5]
    eps, res, info = model_and_info(55, 800, REG_GJR, P, 1, 1, 1, "skewt", dp, end_shock=-2.0)
    kap = O.kappa("skewt", dp)
    assert abs(kap - 0.5) > 0.1  # the skew matters here
    fc = res.forecast(horizon=6)
    expected = O.path_forecast(eps, info, 1, 1, 1, 6, kap)
    np.testing.assert_allclose(fc.variance.iloc[-1].to_numpy(), expected, rtol=1e-8)


def test_analytic_matches_monte_carlo():
    """Spec: method="analytic" must compute it exactly"""
    eps, res, info = model_and_info(56, 800, REG, P, 1, 0, 1, end_shock=-3.0)
    horizon = 10
    fc = res.forecast(horizon=horizon)
    mean, se = O.mc_forecast(eps, info, 1, 0, 1, horizon, O.draw_normal, 400_000, 560)
    z = O.z_bound(ALPHA, horizon)
    diff = np.abs(fc.variance.iloc[-1].to_numpy() - mean)
    assert np.all(diff <= z * se)


def test_analytic_gjr_skewt_matches_monte_carlo():
    """Spec: for gamma terms, use E[z^2 * 1{z<0}] for the fitted distribution"""
    dp = [6.0, -0.5]
    eps, res, info = model_and_info(57, 800, REG_GJR, P, 1, 1, 1, "skewt", dp, end_shock=-2.0)
    horizon = 6
    fc = res.forecast(horizon=horizon)
    mean, se = O.mc_forecast(
        eps, info, 1, 1, 1, horizon, O.draw_skewt(*dp), 400_000, 570
    )
    z = O.z_bound(ALPHA, horizon)
    assert np.all(np.abs(fc.variance.iloc[-1].to_numpy() - mean) <= z * se)


def test_forecasts_from_every_origin():
    """Spec: Forecasts are the exact conditional expectation E[eps_{t+h}^2 | F_t] for every horizon h, given the filtered regime probabilities at t.
    Spec: The filtered probabilities at the origin use the model's distribution and every residual from the first observation of the estimation sample through t (also beyond `last_obs`); the backcast is the estimation backcast.
    """
    eps, res, _ = model_and_info(58, 300, REG, P, 1, 0, 1)
    fc = res.forecast(horizon=4, start=290)
    vp = O.pack(REG, P)
    for origin in (290, 295, 299):
        sub = eps[: origin + 1]
        # The backcast is computed on the estimation sample (all 300 obs).
        info = O.model_inference(eps, vp, 2, 1, 0, 1)
        info = dict(info)
        info["filtered"] = info["filtered"][: origin + 1]
        info["variances"] = info["variances"][: origin + 1]
        bc = info["backcast"]
        s2 = O.regime_variances(sub, info["regimes"], 1, 0, 1, bc)
        info["next_variances"] = s2[-1]
        expected = O.path_forecast(sub, info, 1, 0, 1, 4, 0.5)
        np.testing.assert_allclose(fc.variance.iloc[origin - 290].to_numpy(), expected, rtol=1e-9)


@pytest.mark.parametrize("p,o,q", [(1, 0, 1), (1, 1, 1), (2, 1, 1)])
@pytest.mark.parametrize("dist", ["normal", "skewt"])
def test_k1_forecasts_equal_garch(p, o, q, dist):
    """Spec: With k=1 the model must reproduce arch's existing GARCH(p,o,q) exactly (likelihood, parameters, forecasts)."""
    params = {(1, 0, 1): [0.05, 0.08, 0.90], (1, 1, 1): [0.05, 0.03, 0.08, 0.88],
              (2, 1, 1): [0.05, 0.03, 0.02, 0.08, 0.86]}[(p, o, q)]
    dp = [] if dist == "normal" else [6.0, -0.4]
    eps, _ = O.simulate(59, 600, [params], [[1.0]], p, o, q)
    d = Normal if dist == "normal" else SkewStudent
    g = ZeroMean(eps, volatility=GARCH(p=p, o=o, q=q), distribution=d()).fix(params + dp)
    m = ZeroMean(eps, volatility=MSGARCH(k=1, p=p, o=o, q=q), distribution=d()).fix(params + dp)
    fg = g.forecast(horizon=10, start=500)
    fm = m.forecast(horizon=10, start=500)
    np.testing.assert_allclose(fm.variance.to_numpy(), fg.variance.to_numpy(), rtol=1e-10)


# -------------------------------------------------------------- simulation
def test_simulation_forecast_agrees_with_analytic():
    """Spec: method="simulation" must agree with it in expectation.
    Spec: `simulations.residual_variances[origin, path, h-1]` is the variance of the regime of that path at t+h, and the variance forecast is the mean over paths.
    """
    eps, res, _ = model_and_info(60, 800, REG, P, 1, 0, 1, end_shock=-3.0)
    horizon = 8
    res.model.distribution = Normal(seed=600)
    res = res.model.fix(res.params.to_numpy())
    an = res.forecast(horizon=horizon).variance.iloc[-1].to_numpy()
    sim = res.forecast(horizon=horizon, method="simulation", simulations=50_000)
    paths = sim.simulations.residual_variances[-1]  # simulations x horizon
    mean = paths.mean(0)
    se = paths.std(0, ddof=1) / np.sqrt(paths.shape[0])
    z = O.z_bound(ALPHA, horizon)
    assert np.all(np.abs(mean - an) <= z * se)
    np.testing.assert_allclose(sim.variance.iloc[-1].to_numpy(), mean, rtol=1e-12)


def test_simulation_forecast_gjr_agrees_with_analytic():
    """Spec: method="simulation" must agree with it in expectation."""
    eps, res, _ = model_and_info(61, 800, REG_GJR, P, 1, 1, 1, end_shock=-2.5)
    horizon = 6
    res.model.distribution = Normal(seed=610)
    res = res.model.fix(res.params.to_numpy())
    an = res.forecast(horizon=horizon).variance.iloc[-1].to_numpy()
    sim = res.forecast(horizon=horizon, method="simulation", simulations=50_000)
    paths = sim.simulations.residual_variances[-1]
    se = paths.std(0, ddof=1) / np.sqrt(paths.shape[0])
    assert np.all(np.abs(paths.mean(0) - an) <= O.z_bound(ALPHA, horizon) * se)


def test_bootstrap_raises_value_error():
    """Spec: method="bootstrap" raises ValueError with a clear message.
    Spec: With `method="bootstrap"` a `ValueError` is raised whose message mentions bootstrap.
    """
    _, res, _ = model_and_info(62, 400, REG, P, 1, 0, 1)
    with pytest.raises(ValueError, match="(?i)bootstrap"):
        res.forecast(horizon=2, method="bootstrap", start=300)


# ------------------------------------------------------ regime probabilities
def test_predictive_regime_probabilities():
    """Spec: Forecasts also expose per-horizon predictive regime probabilities.
    Spec: The forecast object has an attribute `regime_probabilities`: a dict with keys `"r0"`, ..., `"r{k-1}"`, each a DataFrame with the same index and columns (`h.1`, ..., `h.H`) as `variance`, holding `Pr(s_{t+h} = j | F_t)`.
    """
    _, res, info = model_and_info(63, 500, REG3, P3, 1, 0, 1)
    horizon = 5
    fc = res.forecast(horizon=horizon)
    probs = fc.regime_probabilities
    assert sorted(probs) == ["r0", "r1", "r2"]
    xi = info["filtered"][-1]
    trans = np.asarray(P3)
    expected = np.array([xi @ np.linalg.matrix_power(trans, h) for h in range(1, horizon + 1)])
    for j in range(3):
        frame = probs[f"r{j}"]
        assert isinstance(frame, pd.DataFrame)
        assert list(frame.columns) == h_columns(horizon)
        assert frame.index.equals(fc.variance.index)
        np.testing.assert_allclose(frame.iloc[-1].to_numpy(), expected[:, j], atol=1e-12)


def test_predictive_probabilities_sum_to_one():
    """Spec: Forecasts also expose per-horizon predictive regime probabilities."""
    _, res, _ = model_and_info(64, 400, REG, P, 1, 0, 1)
    fc = res.forecast(horizon=6, start=390)
    total = sum(fc.regime_probabilities[key].to_numpy() for key in ("r0", "r1"))
    np.testing.assert_allclose(total, 1.0, atol=1e-12)


# --------------------------------------------------------------- simulate
@pytest.fixture(scope="module")
def simulated():
    am = ZeroMean(None, volatility=MSGARCH(), distribution=Normal(seed=650))
    params = O.pack(REG, P)
    return params, am.simulate(params, 40_000)


def test_simulate_has_regime_column(simulated):
    """Spec: simulate() returns the existing columns plus "regime" (integer regime path).
    Spec: The returned DataFrame has the columns `data`, `volatility`, `errors` and `regime`, in that order.
    """
    _, sim = simulated
    assert list(sim.columns) == ["data", "volatility", "errors", "regime"]
    assert np.issubdtype(sim["regime"].dtype, np.integer)
    assert set(np.unique(sim["regime"])) == {0, 1}


def test_simulated_regime_frequencies(simulated):
    """Spec: a first-order Markov chain s_t with transition matrix P (P[a,b] = Pr(s_t=b | s_{t-1}=a))"""
    _, sim = simulated
    s = sim["regime"].to_numpy()
    trans = np.asarray(P)
    pi = O.stationary(trans)
    n = s.shape[0]
    lam = trans[0, 0] + trans[1, 1] - 1.0
    # Variance of the mean of a two-state chain's indicator
    se = np.sqrt(pi[1] * (1 - pi[1]) / n * (1 + lam) / (1 - lam))
    z = O.z_bound(ALPHA, 3)
    assert abs(np.mean(s == 1) - pi[1]) <= z * se
    # Transition frequencies, binomial given the origin state
    for a in (0, 1):
        origin = s[:-1] == a
        stay = np.mean(s[1:][origin] == a)
        se_a = np.sqrt(trans[a, a] * (1 - trans[a, a]) / origin.sum())
        assert abs(stay - trans[a, a]) <= z * se_a


def test_simulated_volatility_is_regime_volatility(simulated):
    """Spec: eps_t = sigma[s_t,t] * z_t, z_t iid from the chosen distribution.
    Spec: `errors` is `eps_t`, `volatility` is `sigma[s_t, t]` (the volatility of the regime that generated the observation), and `regime` is the integer regime `s_t`.
    """
    params, sim = simulated
    e = sim["errors"].to_numpy()
    regimes, _ = O.unpack(params, 2, 1, 0, 1)
    # Rebuild every regime's variance from the simulated residuals, starting
    # from the stored volatility of the first observation's regime in both
    # regimes is not possible, so start after the recursions have forgotten
    # their initial values: compare from t = 2000 on, using the recursion of
    # each regime started at its unconditional variance.
    s = sim["regime"].to_numpy()
    s2 = np.empty((e.shape[0], 2))
    s2[0] = regimes[:, 0] / (1 - regimes[:, 1] - regimes[:, 2])
    for t in range(1, e.shape[0]):
        s2[t] = regimes[:, 0] + regimes[:, 1] * e[t - 1] ** 2 + regimes[:, 2] * s2[t - 1]
    selected = np.sqrt(s2[np.arange(e.shape[0]), s])
    np.testing.assert_allclose(sim["volatility"].to_numpy()[2000:], selected[2000:], rtol=1e-8)
    z = e / sim["volatility"].to_numpy()
    n = z.shape[0]
    zb = O.z_bound(ALPHA, 2)
    assert abs(z.mean()) <= zb / np.sqrt(n)
    assert abs(z.var() - 1.0) <= zb * np.sqrt(2.0 / n)


def test_simulated_gjr_volatility_recursion():
    """Spec: eps_t = sigma[s_t,t] * z_t, z_t iid from the chosen distribution.
    Spec: sum_i gamma_ij*eps[t-i]^2*1{eps[t-i]<0}
    """
    params = O.pack(REG_GJR, P)
    am = ZeroMean(None, volatility=MSGARCH(k=2, p=1, o=1, q=1), distribution=Normal(seed=655))
    sim = am.simulate(params, 5000)
    e = sim["errors"].to_numpy()
    s = sim["regime"].to_numpy()
    reg = np.asarray(REG_GJR)
    s2 = np.empty((e.shape[0], 2))
    s2[0] = reg[:, 0] / (1 - reg[:, 1] - 0.5 * reg[:, 2] - reg[:, 3])
    for t in range(1, e.shape[0]):
        s2[t] = (reg[:, 0] + reg[:, 1] * e[t - 1] ** 2
                 + reg[:, 2] * e[t - 1] ** 2 * (e[t - 1] < 0) + reg[:, 3] * s2[t - 1])
    selected = np.sqrt(s2[np.arange(e.shape[0]), s])
    # The recursions forget their (unknown) starting values geometrically.
    np.testing.assert_allclose(sim["volatility"].to_numpy()[2000:], selected[2000:], rtol=1e-8)


def test_simulate_reproducible_with_seeded_distribution():
    """Spec: simulate() returns the existing columns plus "regime" (integer regime path).
    Spec: The regime draws use the random number generator of the model's distribution, so a model whose distribution was created with a `seed` simulates the same DataFrame every time.
    """
    params = O.pack(REG, P)
    a = ZeroMean(None, volatility=MSGARCH(), distribution=Normal(seed=7)).simulate(params, 500)
    b = ZeroMean(None, volatility=MSGARCH(), distribution=Normal(seed=7)).simulate(params, 500)
    pd.testing.assert_frame_equal(a, b)


def test_simulate_constant_mean_and_students_t():
    """Spec: simulate() returns the existing columns plus "regime" (integer regime path)."""
    am = ConstantMean(None, volatility=MSGARCH(k=3), distribution=StudentsT(seed=8))
    params = np.concatenate([[0.1], O.pack(REG3, P3), [8.0]])
    sim = am.simulate(params, 3000)
    assert list(sim.columns) == ["data", "volatility", "errors", "regime"]
    np.testing.assert_allclose(sim["data"] - sim["errors"], 0.1, atol=1e-12)
    assert set(np.unique(sim["regime"])) <= {0, 1, 2}
