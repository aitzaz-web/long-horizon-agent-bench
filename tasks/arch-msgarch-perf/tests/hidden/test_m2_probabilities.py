"""Milestone 2: filtered and smoothed regime probabilities.

Oracle: brute-force posterior marginals by enumerating every regime path.
"""

import numpy as np
import pandas as pd
import pytest

import _msoracle as O
from arch.univariate import MSGARCH, ConstantMean, StudentsT, ZeroMean

ATOL = 1e-9

REG2 = [[0.05, 0.05, 0.90], [0.80, 0.15, 0.70]]
P2 = [[0.95, 0.05], [0.10, 0.90]]
REG3 = [[0.05, 0.05, 0.90], [0.30, 0.10, 0.80], [1.00, 0.20, 0.60]]
P3 = [[0.90, 0.07, 0.03], [0.10, 0.80, 0.10], [0.05, 0.25, 0.70]]


def enumerate_case(seed, nobs, regimes, trans, k, dist="normal", dp=(), mean=None):
    eps, _ = O.simulate(seed, nobs, regimes, trans, 1, 0, 1)
    vp = O.pack(regimes, trans)
    reg, tr = O.unpack(vp, k, 1, 0, 1)
    if mean is None:
        bc = O.backcast(eps)
    else:
        bc = O.ols_backcast(eps + mean, np.ones((nobs, 1)))
    s2 = O.regime_variances(eps, reg, 1, 0, 1, bc)[:-1]
    ld = O.log_densities(dist, dp, eps, s2)
    _, pred, filt, smo = O.brute_force(ld, tr)
    return eps, vp, pred, filt, smo, s2


@pytest.fixture(scope="module")
def k2():
    eps, vp, pred, filt, smo, s2 = enumerate_case(21, 10, REG2, P2, 2)
    res = ZeroMean(eps, volatility=MSGARCH()).fix(vp)
    return res, pred, filt, smo, s2


@pytest.fixture(scope="module")
def k3():
    eps, vp, pred, filt, smo, s2 = enumerate_case(22, 7, REG3, P3, 3)
    res = ZeroMean(eps, volatility=MSGARCH(k=3)).fix(vp)
    return res, pred, filt, smo, s2


def test_filtered_matches_enumeration_k2(k2):
    """Spec: Results expose filtered_probabilities and smoothed_probabilities (Kim smoother) as T x k DataFrames
    Spec: `filtered_probabilities` is `Pr(s_t = j | F_t)`.
    """
    res, _, filt, _, _ = k2
    np.testing.assert_allclose(res.filtered_probabilities.to_numpy(), filt, atol=ATOL)


def test_smoothed_matches_enumeration_k2(k2):
    """Spec: Results expose filtered_probabilities and smoothed_probabilities (Kim smoother) as T x k DataFrames
    Spec: `smoothed_probabilities` is `Pr(s_t = j | F_T)` where T is the last observation of the estimation sample, computed by the Kim smoother.
    """
    res, _, _, smo, _ = k2
    np.testing.assert_allclose(res.smoothed_probabilities.to_numpy(), smo, atol=ATOL)


def test_filtered_matches_enumeration_k3(k3):
    """Spec: Results expose filtered_probabilities and smoothed_probabilities (Kim smoother) as T x k DataFrames"""
    res, _, filt, _, _ = k3
    np.testing.assert_allclose(res.filtered_probabilities.to_numpy(), filt, atol=ATOL)


def test_smoothed_matches_enumeration_k3(k3):
    """Spec: Results expose filtered_probabilities and smoothed_probabilities (Kim smoother) as T x k DataFrames"""
    res, _, _, smo, _ = k3
    np.testing.assert_allclose(res.smoothed_probabilities.to_numpy(), smo, atol=ATOL)


def test_smoothed_differs_from_filtered(k2):
    """Spec: smoothed_probabilities (Kim smoother)"""
    res, _, filt, smo, _ = k2
    # The oracle's smoothed and filtered marginals differ on this series, so an
    # implementation that returns the filter as the smoother fails here.
    assert np.max(np.abs(smo - filt)[:-1]) > 1e-3
    np.testing.assert_allclose(res.smoothed_probabilities.to_numpy()[:-1], smo[:-1], atol=ATOL)


def test_last_smoothed_equals_last_filtered(k2):
    """Spec: smoothed_probabilities (Kim smoother)"""
    res, _, filt, _, _ = k2
    np.testing.assert_allclose(res.smoothed_probabilities.to_numpy()[-1], filt[-1], atol=ATOL)


def test_columns_and_index(k3):
    """Spec: with the data's index and columns "r0".."r{k-1}", plus regime_variances (T x k)."""
    res = k3[0]
    for frame in (res.filtered_probabilities, res.smoothed_probabilities, res.regime_variances):
        assert isinstance(frame, pd.DataFrame)
        assert list(frame.columns) == ["r0", "r1", "r2"]
        assert frame.shape == (7, 3)


def test_rows_sum_to_one_and_in_unit_interval(k3):
    """Spec: Each row of the regime probabilities sums to 1 and every value is in [0, 1]."""
    res = k3[0]
    for frame in (res.filtered_probabilities, res.smoothed_probabilities):
        values = frame.to_numpy()
        np.testing.assert_allclose(values.sum(1), 1.0, atol=1e-12)
        assert np.all(values >= 0.0) and np.all(values <= 1.0)


def test_regime_variances_match_recursion(k2):
    """Spec: plus regime_variances (T x k).
    Spec: `regime_variances` is `sigma2[j, t]`.
    """
    res, _, _, _, s2 = k2
    np.testing.assert_allclose(res.regime_variances.to_numpy(), s2, rtol=1e-12)


def test_conditional_volatility_is_mixture(k2):
    """Spec: conditional_volatility is the square root of the one-step mixture variance sum_j Pr(s_t=j | F_{t-1}) * sigma2[j,t]."""
    res, pred, _, _, s2 = k2
    expected = np.sqrt((pred * s2).sum(1))
    np.testing.assert_allclose(np.asarray(res.conditional_volatility), expected, rtol=1e-9)


def test_conditional_volatility_k3(k3):
    """Spec: conditional_volatility is the square root of the one-step mixture variance sum_j Pr(s_t=j | F_{t-1}) * sigma2[j,t]."""
    res, pred, _, _, s2 = k3
    expected = np.sqrt((pred * s2).sum(1))
    np.testing.assert_allclose(np.asarray(res.conditional_volatility), expected, rtol=1e-9)


def test_probabilities_use_the_model_distribution():
    """Spec: All existing distributions (Normal, StudentsT, SkewStudent, GeneralizedError) are supported, with distribution parameters shared across regimes."""
    eps, vp, pred, filt, smo, s2 = enumerate_case(23, 10, REG2, P2, 2, "t", [7.0], mean=0.1)
    am = ConstantMean(eps + 0.1, volatility=MSGARCH(), distribution=StudentsT())
    res = am.fix(np.concatenate([[0.1], vp, [7.0]]))
    np.testing.assert_allclose(res.filtered_probabilities.to_numpy(), filt, atol=ATOL)
    np.testing.assert_allclose(res.smoothed_probabilities.to_numpy(), smo, atol=ATOL)
    np.testing.assert_allclose(
        np.asarray(res.conditional_volatility), np.sqrt((pred * s2).sum(1)), rtol=1e-9
    )


def test_fitted_result_exposes_probabilities():
    """Spec: Results expose filtered_probabilities and smoothed_probabilities (Kim smoother) as T x k DataFrames with the data's index"""
    eps, _ = O.simulate(24, 600, REG2, P2, 1, 0, 1)
    idx = pd.date_range("2000-01-03", periods=600, freq="B")
    y = pd.Series(eps, index=idx, name="y")
    res = ZeroMean(y, volatility=MSGARCH()).fit(disp="off")
    info = O.model_inference(eps, res.params.to_numpy(), 2, 1, 0, 1)
    for frame in (res.filtered_probabilities, res.smoothed_probabilities, res.regime_variances):
        assert frame.index.equals(idx)
        assert list(frame.columns) == ["r0", "r1"]
    np.testing.assert_allclose(res.filtered_probabilities.to_numpy(), info["filtered"], atol=1e-8)
    np.testing.assert_allclose(res.smoothed_probabilities.to_numpy(), info["smoothed"], atol=1e-8)
    np.testing.assert_allclose(res.regime_variances.to_numpy(), info["variances"], rtol=1e-10)
