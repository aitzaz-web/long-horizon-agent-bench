"""Milestone 6: integration with arch's models, entry points and results.

Oracle: the log-space forward algorithm on residuals computed by hand for
each mean model, and the parameter names and behaviors stated in the spec.
"""

import numpy as np
import pandas as pd
import pytest

import _msoracle as O
import arch.univariate as au
from arch.univariate import (
    ARX,
    HARX,
    LS,
    MSGARCH,
    ConstantMean,
    GeneralizedError,
    Normal,
    SkewStudent,
    StudentsT,
    ZeroMean,
    arch_model,
)

RTOL = 1e-9
REG = [[0.05, 0.05, 0.90], [0.80, 0.15, 0.70]]
P = [[0.95, 0.05], [0.10, 0.90]]
VP = O.pack(REG, P)
DISTS = {
    "normal": (Normal, []),
    "t": (StudentsT, [7.0]),
    "skewt": (SkewStudent, [6.0, -0.3]),
    "ged": (GeneralizedError, [1.5]),
}


@pytest.fixture(scope="module")
def series():
    eps, _ = O.simulate(71, 600, REG, P, 1, 0, 1)
    idx = pd.date_range("2001-01-01", periods=600, freq="B")
    return eps, idx


def oracle_loglik(resid, dist="normal", dp=(), y=None, x=None):
    """Log-likelihood on given residuals; the backcast is arch's, computed from
    the OLS residuals of regressing y on x (as the mean models do)."""
    bc = None if x is None else O.ols_backcast(y, x)
    return O.model_inference(resid, VP, 2, 1, 0, 1, dist, dp, bc=bc)["loglik"]


# ------------------------------------------------------------------- API
def test_exported_from_arch_univariate():
    """Spec: New volatility process MSGARCH(k=2, p=1, o=0, q=1), exported from arch.univariate"""
    assert "MSGARCH" in au.__all__
    assert au.MSGARCH is MSGARCH


def test_defaults():
    """Spec: New volatility process MSGARCH(k=2, p=1, o=0, q=1)
    Spec: The instance has attributes `k`, `p`, `o` and `q`, and `num_params` is `k * (1 + p + o + q) + k * (k - 1)`.
    """
    v = MSGARCH()
    assert (v.k, v.p, v.o, v.q) == (2, 1, 0, 1)
    assert v.num_params == 8


def test_parameter_names_default():
    """Spec: Parameters, in order and with these exact names: for each regime j: "omega.r{j}", "alpha[i].r{j}", "gamma[i].r{j}", "beta[i].r{j}"; then transition probabilities "p.r{a}->r{b}" for b < k-1, row by row (the last column is implied as 1 minus the row sum)."""
    assert MSGARCH().parameter_names() == [
        "omega.r0", "alpha[1].r0", "beta[1].r0",
        "omega.r1", "alpha[1].r1", "beta[1].r1",
        "p.r0->r0", "p.r1->r0",
    ]


def test_parameter_names_k3_gjr():
    """Spec: Parameters, in order and with these exact names: for each regime j: "omega.r{j}", "alpha[i].r{j}", "gamma[i].r{j}", "beta[i].r{j}"; then transition probabilities "p.r{a}->r{b}" for b < k-1, row by row"""
    names = MSGARCH(k=3, p=2, o=1, q=1).parameter_names()
    expected = []
    for j in range(3):
        expected += [f"omega.r{j}", f"alpha[1].r{j}", f"alpha[2].r{j}",
                     f"gamma[1].r{j}", f"beta[1].r{j}"]
    expected += ["p.r0->r0", "p.r0->r1", "p.r1->r0", "p.r1->r1", "p.r2->r0", "p.r2->r1"]
    assert names == expected


def test_parameter_names_k1():
    """Spec: General k >= 1
    Spec: With `k = 1` there are no transition parameters.
    """
    assert MSGARCH(k=1).parameter_names() == ["omega.r0", "alpha[1].r0", "beta[1].r0"]


def test_arch_model_entry_point(series):
    """Spec: via arch_model(..., vol="MSGARCH", k=...)"""
    eps, _ = series
    am = arch_model(eps, vol="MSGARCH", k=3, p=1, o=1, q=1, dist="t")
    v = am.volatility
    assert isinstance(v, MSGARCH)
    assert (v.k, v.p, v.o, v.q) == (3, 1, 1, 1)
    assert isinstance(am.distribution, StudentsT)
    assert isinstance(am, ConstantMean)


def test_arch_model_default_k(series):
    """Spec: via arch_model(..., vol="MSGARCH", k=...)"""
    eps, _ = series
    am = arch_model(eps, mean="zero", vol="msgarch")
    assert isinstance(am.volatility, MSGARCH)
    assert am.volatility.k == 2
    res = am.fix(VP)
    assert res.loglikelihood == pytest.approx(oracle_loglik(eps), rel=RTOL)


# ------------------------------------------------------------ mean models
def test_zero_mean(series):
    """Spec: usable with every existing mean model (ZeroMean, ConstantMean, ARX, HARX, LS)"""
    eps, idx = series
    y = pd.Series(eps, index=idx)
    res = ZeroMean(y, volatility=MSGARCH()).fix(VP)
    assert res.loglikelihood == pytest.approx(oracle_loglik(eps), rel=RTOL)


def test_constant_mean(series):
    """Spec: usable with every existing mean model (ZeroMean, ConstantMean, ARX, HARX, LS)"""
    eps, _ = series
    y = eps + 0.2
    res = ConstantMean(y, volatility=MSGARCH()).fix(np.concatenate([[0.15], VP]))
    x = np.ones((y.shape[0], 1))
    assert res.loglikelihood == pytest.approx(oracle_loglik(y - 0.15, y=y, x=x), rel=RTOL)


def test_arx(series):
    """Spec: usable with every existing mean model (ZeroMean, ConstantMean, ARX, HARX, LS)"""
    eps, _ = series
    y = eps.copy()
    for t in range(1, y.shape[0]):
        y[t] += 0.3 * y[t - 1]
    res = ARX(y, lags=1, volatility=MSGARCH()).fix(np.concatenate([[0.05, 0.25], VP]))
    resid = y[1:] - 0.05 - 0.25 * y[:-1]
    x = np.column_stack([np.ones(y.shape[0] - 1), y[:-1]])
    assert res.loglikelihood == pytest.approx(oracle_loglik(resid, y=y[1:], x=x), rel=RTOL)


def test_harx(series):
    """Spec: usable with every existing mean model (ZeroMean, ConstantMean, ARX, HARX, LS)"""
    eps, _ = series
    y = eps + 0.1
    res = HARX(y, lags=[1, 3], volatility=MSGARCH()).fix(np.concatenate([[0.1, 0.2, -0.1], VP]))
    t = np.arange(3, y.shape[0])
    har3 = (y[t - 1] + y[t - 2] + y[t - 3]) / 3
    resid = y[t] - 0.1 - 0.2 * y[t - 1] + 0.1 * har3
    x = np.column_stack([np.ones(t.shape[0]), y[t - 1], har3])
    assert res.loglikelihood == pytest.approx(oracle_loglik(resid, y=y[t], x=x), rel=RTOL)


def test_ls(series):
    """Spec: usable with every existing mean model (ZeroMean, ConstantMean, ARX, HARX, LS)"""
    eps, _ = series
    rs = np.random.default_rng(72)
    x = rs.standard_normal((eps.shape[0], 2))
    y = 0.1 + x @ np.array([0.5, -0.2]) + eps
    res = LS(y, x, volatility=MSGARCH()).fix(np.concatenate([[0.1, 0.5, -0.2], VP]))
    xc = np.column_stack([np.ones(y.shape[0]), x])
    assert res.loglikelihood == pytest.approx(oracle_loglik(eps, y=y, x=xc), rel=RTOL)


@pytest.mark.parametrize("dist", ["normal", "t", "skewt", "ged"])
def test_every_distribution(series, dist):
    """Spec: All existing distributions (Normal, StudentsT, SkewStudent, GeneralizedError) are supported, with distribution parameters shared across regimes."""
    eps, _ = series
    cls, dp = DISTS[dist]
    res = ZeroMean(eps, volatility=MSGARCH(), distribution=cls()).fix(np.concatenate([VP, dp]))
    assert res.loglikelihood == pytest.approx(oracle_loglik(eps, dist, dp), rel=RTOL)


@pytest.mark.parametrize("dist", ["t", "skewt", "ged"])
def test_fit_every_distribution(series, dist):
    """Spec: All existing distributions (Normal, StudentsT, SkewStudent, GeneralizedError) are supported, with distribution parameters shared across regimes."""
    eps, _ = series
    cls, _ = DISTS[dist]
    am = ZeroMean(eps, volatility=MSGARCH(), distribution=cls())
    res = am.fit(disp="off")
    names = MSGARCH().parameter_names() + cls().parameter_names()
    assert list(res.params.index) == names
    # Within the estimation the maximum is at least as good as the truth
    dp = DISTS[dist][1]
    assert res.loglikelihood >= am.fix(np.concatenate([VP, dp])).loglikelihood - 0.01


@pytest.mark.parametrize(
    "model",
    ["zero", "constant", "arx", "harx", "ls"],
)
def test_forecast_with_every_mean_model(series, model):
    """Spec: usable with every existing mean model (ZeroMean, ConstantMean, ARX, HARX, LS)"""
    eps, _ = series
    rs = np.random.default_rng(73)
    x = rs.standard_normal((eps.shape[0], 1))
    if model == "zero":
        am, mp = ZeroMean(eps, volatility=MSGARCH()), []
    elif model == "constant":
        am, mp = ConstantMean(eps, volatility=MSGARCH()), [0.0]
    elif model == "arx":
        am, mp = ARX(eps, lags=1, volatility=MSGARCH()), [0.0, 0.1]
    elif model == "harx":
        am, mp = HARX(eps, lags=[1, 3], volatility=MSGARCH()), [0.0, 0.1, 0.1]
    else:
        am, mp = LS(eps, x, volatility=MSGARCH()), [0.0, 0.1]
    res = am.fix(np.concatenate([mp, VP]))
    # LS needs future values of its regressor; a single origin and 3 steps
    fc = res.forecast(horizon=3, x=np.zeros((1, 3)) if model == "ls" else None)
    assert fc.variance.shape == (1, 3)
    assert np.all(np.isfinite(fc.variance.to_numpy()))
    assert sorted(fc.regime_probabilities) == ["r0", "r1"]


# ----------------------------------------------------- sample and results
def test_first_and_last_obs_fix(series):
    """Spec: Values outside the fitted sample (first_obs/last_obs) are NaN."""
    eps, idx = series
    y = pd.Series(eps, index=idx)
    res = ZeroMean(y, volatility=MSGARCH()).fix(VP, first_obs=100, last_obs=500)
    sub = eps[100:500]
    info = O.model_inference(sub, VP, 2, 1, 0, 1)
    assert res.loglikelihood == pytest.approx(info["loglik"], rel=RTOL)
    for frame, key in (
        (res.filtered_probabilities, "filtered"),
        (res.smoothed_probabilities, "smoothed"),
        (res.regime_variances, "variances"),
    ):
        assert frame.shape == (600, 2)
        assert frame.index.equals(idx)
        values = frame.to_numpy()
        assert np.all(np.isnan(values[:100])) and np.all(np.isnan(values[500:]))
        np.testing.assert_allclose(values[100:500], info[key], rtol=1e-8, atol=1e-10)
    vol = np.asarray(res.conditional_volatility)
    assert np.all(np.isnan(vol[:100])) and np.all(np.isnan(vol[500:]))
    expected = np.sqrt((info["predicted"] * info["variances"]).sum(1))
    np.testing.assert_allclose(vol[100:500], expected, rtol=1e-9)


def test_first_and_last_obs_fit_with_dates(series):
    """Spec: fit() honors first_obs, last_obs, update_freq, disp"""
    eps, idx = series
    y = pd.Series(eps, index=idx)
    am = ZeroMean(y, volatility=MSGARCH())
    res = am.fit(first_obs=idx[50], last_obs=idx[550], disp="off")
    assert res.fit_start == 50 and res.fit_stop == 550
    assert res.nobs == 500
    filt = res.filtered_probabilities.to_numpy()
    assert np.all(np.isnan(filt[:50])) and np.all(np.isnan(filt[550:]))
    assert np.all(np.isfinite(filt[50:550]))
    info = O.model_inference(eps[50:550], res.params.to_numpy(), 2, 1, 0, 1)
    assert res.loglikelihood == pytest.approx(info["loglik"], rel=1e-8)


def test_disp_off_prints_nothing(series, capsys):
    """Spec: fit() honors first_obs, last_obs, update_freq, disp"""
    eps, _ = series
    ZeroMean(eps, volatility=MSGARCH()).fit(disp="off", update_freq=0)
    assert capsys.readouterr().out == ""


def test_update_freq_prints_iterations(series, capsys):
    """Spec: fit() honors first_obs, last_obs, update_freq, disp"""
    eps, _ = series
    ZeroMean(eps, volatility=MSGARCH()).fit(update_freq=2, disp="final")
    out = capsys.readouterr().out
    lines = [line for line in out.splitlines() if line.startswith("Iteration:")]
    assert lines
    numbers = [int(line.split()[1].rstrip(",")) for line in lines]
    assert all(n % 2 == 0 for n in numbers)


def test_fix_returns_fixed_result(series):
    """Spec: fix() works"""
    eps, _ = series
    res = ZeroMean(eps, volatility=MSGARCH()).fix(VP)
    np.testing.assert_allclose(res.params.to_numpy(), VP, rtol=1e-12)
    assert list(res.params.index) == MSGARCH().parameter_names()


def test_summary_shows_parameter_names(series):
    """Spec: summary() shows all parameters with the names above."""
    eps, _ = series
    am = ConstantMean(eps, volatility=MSGARCH(k=3, o=1), distribution=StudentsT())
    res = am.fit(disp="off")
    text = str(res.summary())
    for name in MSGARCH(k=3, o=1).parameter_names() + ["nu", "mu"]:
        assert name in text
    fixed = am.fix(res.params.to_numpy())
    text = str(fixed.summary())
    for name in MSGARCH(k=3, o=1).parameter_names():
        assert name in text


def test_std_errors_available(series):
    """Spec: fit() honors first_obs, last_obs, update_freq, disp; fix() works; summary() shows all parameters with the names above."""
    eps, _ = series
    res = ZeroMean(eps, volatility=MSGARCH()).fit(disp="off")
    se = res.std_err
    assert list(se.index) == MSGARCH().parameter_names()
    assert np.all(np.isfinite(se.to_numpy()[[0, 2, 3, 5, 6, 7]]))


def test_simulate_with_arx():
    """Spec: usable with every existing mean model (ZeroMean, ConstantMean, ARX, HARX, LS)"""
    am = ARX(None, lags=1, volatility=MSGARCH(), distribution=Normal(seed=74))
    sim = am.simulate(np.concatenate([[0.0, 0.3], VP]), 500)
    assert list(sim.columns) == ["data", "volatility", "errors", "regime"]
    assert sim.shape == (500, 4)
