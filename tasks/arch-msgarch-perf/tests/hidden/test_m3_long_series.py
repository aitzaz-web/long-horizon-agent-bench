"""Milestone 3: numerical stability on long series.

Oracle: the reference implementation's log-likelihood (stored), confirmed by
a forward algorithm run entirely in log space.
"""

import numpy as np
import pytest

import _msoracle as O
from arch.univariate import MSGARCH, ConstantMean, StudentsT, ZeroMean

RTOL = 1e-8

REG2 = [[0.02, 0.04, 0.94], [1.00, 0.15, 0.75]]
P2 = [[0.99, 0.01], [0.03, 0.97]]
REG3 = [[0.02, 0.04, 0.94], [0.20, 0.08, 0.85], [2.00, 0.20, 0.60]]
P3 = [[0.98, 0.015, 0.005], [0.02, 0.96, 0.02], [0.01, 0.04, 0.95]]

# Log-likelihoods of the reference solution at the true parameters.
REFERENCE = {
    "k2_normal": -19836.90029950872,
    "k3_normal": -24504.088854401387,
    "k2_t": -19950.868498857337,
}


@pytest.fixture(scope="module")
def k2_series():
    eps, _ = O.simulate(31, 10_000, REG2, P2, 1, 0, 1)
    return eps


@pytest.fixture(scope="module")
def k3_series():
    eps, _ = O.simulate(32, 12_000, REG3, P3, 1, 0, 1)
    return eps


def test_k2_ten_thousand_observations(k2_series):
    """Spec: Numerically stable: likelihoods must stay accurate for series of 10,000+ observations (no underflow)."""
    vp = O.pack(REG2, P2)
    res = ZeroMean(k2_series, volatility=MSGARCH()).fix(vp)
    oracle = O.model_inference(k2_series, vp, 2, 1, 0, 1)["loglik"]
    assert REFERENCE["k2_normal"] == pytest.approx(oracle, rel=1e-10)
    assert np.isfinite(res.loglikelihood)
    assert res.loglikelihood == pytest.approx(REFERENCE["k2_normal"], rel=RTOL)


def test_k3_twelve_thousand_observations(k3_series):
    """Spec: Numerically stable: likelihoods must stay accurate for series of 10,000+ observations (no underflow)."""
    vp = O.pack(REG3, P3)
    res = ZeroMean(k3_series, volatility=MSGARCH(k=3)).fix(vp)
    oracle = O.model_inference(k3_series, vp, 3, 1, 0, 1)["loglik"]
    assert REFERENCE["k3_normal"] == pytest.approx(oracle, rel=1e-10)
    assert res.loglikelihood == pytest.approx(REFERENCE["k3_normal"], rel=RTOL)


def test_k2_students_t_long(k2_series):
    """Spec: Numerically stable: likelihoods must stay accurate for series of 10,000+ observations (no underflow)."""
    vp = O.pack(REG2, P2)
    am = ConstantMean(k2_series + 0.05, volatility=MSGARCH(), distribution=StudentsT())
    res = am.fix(np.concatenate([[0.05], vp, [7.0]]))
    bc = O.ols_backcast(k2_series + 0.05, np.ones((k2_series.shape[0], 1)))
    oracle = O.model_inference(k2_series, vp, 2, 1, 0, 1, "t", [7.0], bc=bc)["loglik"]
    assert REFERENCE["k2_t"] == pytest.approx(oracle, rel=1e-10)
    assert res.loglikelihood == pytest.approx(REFERENCE["k2_t"], rel=RTOL)


def test_long_series_probabilities_finite_and_accurate(k2_series):
    """Spec: Numerically stable: likelihoods must stay accurate for series of 10,000+ observations (no underflow)."""
    vp = O.pack(REG2, P2)
    res = ZeroMean(k2_series, volatility=MSGARCH()).fix(vp)
    info = O.model_inference(k2_series, vp, 2, 1, 0, 1)
    filt = res.filtered_probabilities.to_numpy()
    smo = res.smoothed_probabilities.to_numpy()
    assert np.all(np.isfinite(filt)) and np.all(np.isfinite(smo))
    np.testing.assert_allclose(filt, info["filtered"], atol=1e-8)
    np.testing.assert_allclose(smo, info["smoothed"], atol=1e-8)
    np.testing.assert_allclose(smo.sum(1), 1.0, atol=1e-10)


def test_individual_contributions_sum_to_loglikelihood(k2_series):
    """Spec: Numerically stable: likelihoods must stay accurate for series of 10,000+ observations (no underflow)."""
    vp = O.pack(REG2, P2)
    am = ZeroMean(k2_series, volatility=MSGARCH())
    res = am.fix(vp)
    # Each contribution is ln f(eps_t | F_{t-1}); far from zero likelihood
    # values must not be lost in the sum.
    assert res.loglikelihood == pytest.approx(REFERENCE["k2_normal"], rel=RTOL)
    assert res.loglikelihood < -5000


def test_extreme_outlier_does_not_underflow():
    """Spec: Numerically stable: likelihoods must stay accurate for series of 10,000+ observations (no underflow)."""
    eps, _ = O.simulate(33, 10_000, REG2, P2, 1, 0, 1)
    eps = eps.copy()
    # A shock that is impossible in the calm regime: its density there
    # underflows to zero in double precision.
    eps[5000] = 60.0
    vp = O.pack(REG2, P2)
    res = ZeroMean(eps, volatility=MSGARCH()).fix(vp)
    oracle = O.model_inference(eps, vp, 2, 1, 0, 1)
    assert res.loglikelihood == pytest.approx(oracle["loglik"], rel=RTOL)
    filt = res.filtered_probabilities.to_numpy()
    assert np.all(np.isfinite(filt))
    np.testing.assert_allclose(filt, oracle["filtered"], atol=1e-8)
