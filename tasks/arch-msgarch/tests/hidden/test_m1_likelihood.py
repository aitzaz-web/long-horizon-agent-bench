"""Milestone 1: the likelihood at fixed parameters.

Oracle: brute-force enumeration over every regime path for short series
(k=2, T=10 and k=3, T=7), and arch's existing GARCH for k=1.
"""

import numpy as np
import pytest

import _msoracle as O
from arch.univariate import (
    GARCH,
    MSGARCH,
    ConstantMean,
    GeneralizedError,
    Normal,
    SkewStudent,
    StudentsT,
    ZeroMean,
)

RTOL = 1e-9

REG2 = [[0.05, 0.05, 0.90], [0.50, 0.15, 0.70]]
P2 = [[0.95, 0.05], [0.10, 0.90]]
REG2_GJR = [[0.05, 0.03, 0.06, 0.88], [0.40, 0.10, 0.15, 0.65]]
REG3 = [[0.05, 0.05, 0.90], [0.30, 0.10, 0.80], [1.00, 0.20, 0.60]]
P3 = [[0.90, 0.07, 0.03], [0.10, 0.80, 0.10], [0.05, 0.25, 0.70]]
DIST = {"normal": Normal, "t": StudentsT, "skewt": SkewStudent, "ged": GeneralizedError}


def short_series(seed, nobs, regimes, trans, p=1, o=0, q=1):
    eps, _ = O.simulate(seed, nobs, regimes, trans, p, o, q)
    return eps


def brute_loglik(eps, vp, k, p, o, q, dist="normal", dist_params=(), bc=None):
    regimes, trans = O.unpack(vp, k, p, o, q)
    bc = O.backcast(eps) if bc is None else bc
    s2 = O.regime_variances(eps, regimes, p, o, q, bc)[:-1]
    ld = O.log_densities(dist, dist_params, eps, s2)
    return O.brute_force(ld, trans)[0]


def fixed_loglik(eps, vol, vp, dist="normal", dist_params=(), mean=None):
    d = DIST[dist]()
    if mean is None:
        am = ZeroMean(eps, volatility=vol, distribution=d)
        params = np.concatenate([vp, dist_params])
    else:
        am = ConstantMean(eps + mean, volatility=vol, distribution=d)
        params = np.concatenate([[mean], vp, dist_params])
    return am.fix(params).loglikelihood


def test_k2_garch_normal_matches_enumeration():
    """Spec: Each regime j has its own GJR-GARCH(p,o,q) recursion, all run in parallel on the common residual
    Spec: The log-likelihood is `sum_t ln( sum_j Pr(s_t=j | F_{t-1}) * f(eps_t | s_t=j, F_{t-1}) )` over the estimation sample.
    """
    eps = short_series(1, 10, REG2, P2)
    vp = O.pack(REG2, P2)
    expected = brute_loglik(eps, vp, 2, 1, 0, 1)
    actual = fixed_loglik(eps, MSGARCH(k=2, p=1, o=0, q=1), vp)
    assert actual == pytest.approx(expected, rel=RTOL)


@pytest.mark.parametrize("seed", [2, 3, 4])
def test_k2_several_series(seed):
    """Spec: a first-order Markov chain s_t with transition matrix P (P[a,b] = Pr(s_t=b | s_{t-1}=a))"""
    eps = short_series(seed, 10, REG2, P2)
    vp = O.pack(REG2, P2)
    expected = brute_loglik(eps, vp, 2, 1, 0, 1)
    assert fixed_loglik(eps, MSGARCH(), vp) == pytest.approx(expected, rel=RTOL)


def test_k2_gjr_students_t_constant_mean():
    """Spec: sum_i gamma_ij*eps[t-i]^2*1{eps[t-i]<0}
    Spec: The backcast is the value arch already uses for GARCH models: the model computes it in `fit()` and `fix()` from the residuals at the mean model's starting values, and every regime uses it.
    """
    eps = short_series(5, 10, REG2_GJR, P2, 1, 1, 1)
    vp = O.pack(REG2_GJR, P2)
    # The backcast comes from the residuals at the mean model's starting
    # value (the sample mean), as for arch's GARCH.
    bc = O.ols_backcast(eps + 0.3, np.ones((10, 1)))
    expected = brute_loglik(eps, vp, 2, 1, 1, 1, "t", [7.0], bc=bc)
    actual = fixed_loglik(
        eps, MSGARCH(k=2, p=1, o=1, q=1), vp, "t", [7.0], mean=0.3
    )
    assert actual == pytest.approx(expected, rel=RTOL)


def test_k2_higher_order_lags():
    """Spec: General k >= 1, with p, o, q shared across regimes."""
    reg = [[0.05, 0.03, 0.02, 0.50, 0.40], [0.40, 0.10, 0.05, 0.40, 0.30]]
    eps = short_series(6, 10, reg, P2, 2, 0, 2)
    vp = O.pack(reg, P2)
    expected = brute_loglik(eps, vp, 2, 2, 0, 2)
    actual = fixed_loglik(eps, MSGARCH(k=2, p=2, o=0, q=2), vp)
    assert actual == pytest.approx(expected, rel=RTOL)


def test_k2_arch_only():
    """Spec: General k >= 1, with p, o, q shared across regimes."""
    reg = [[0.3, 0.2], [1.5, 0.5]]
    eps = short_series(7, 10, reg, P2, 1, 0, 0)
    vp = O.pack(reg, P2)
    expected = brute_loglik(eps, vp, 2, 1, 0, 0)
    actual = fixed_loglik(eps, MSGARCH(k=2, p=1, o=0, q=0), vp)
    assert actual == pytest.approx(expected, rel=RTOL)


def test_k3_garch_normal_matches_enumeration():
    """Spec: General k >= 1"""
    eps = short_series(8, 7, REG3, P3)
    vp = O.pack(REG3, P3)
    expected = brute_loglik(eps, vp, 3, 1, 0, 1)
    assert fixed_loglik(eps, MSGARCH(k=3), vp) == pytest.approx(expected, rel=RTOL)


def test_k3_ged():
    """Spec: All existing distributions (Normal, StudentsT, SkewStudent, GeneralizedError) are supported, with distribution parameters shared across regimes."""
    eps = short_series(9, 7, REG3, P3)
    vp = O.pack(REG3, P3)
    expected = brute_loglik(eps, vp, 3, 1, 0, 1, "ged", [1.5])
    actual = fixed_loglik(eps, MSGARCH(k=3), vp, "ged", [1.5])
    assert actual == pytest.approx(expected, rel=RTOL)


def test_initial_regime_distribution_is_stationary():
    """Spec: Initial regime distribution: the stationary distribution of P.
    Spec: `Pr(s_t = j | F_{t-1})` for the first observation of the sample is the stationary distribution of P.
    """
    # A very persistent, asymmetric chain makes the first observation's
    # regime distribution matter a lot.
    trans = [[0.99, 0.01], [0.04, 0.96]]
    reg = [[0.05, 0.05, 0.90], [2.0, 0.10, 0.60]]
    eps = short_series(10, 10, reg, trans)
    vp = O.pack(reg, trans)
    expected = brute_loglik(eps, vp, 2, 1, 0, 1)
    assert fixed_loglik(eps, MSGARCH(), vp) == pytest.approx(expected, rel=RTOL)


def test_transition_matrix_orientation():
    """Spec: P[a,b] = Pr(s_t=b | s_{t-1}=a)"""
    trans = [[0.6, 0.4], [0.02, 0.98]]
    reg = [[0.05, 0.05, 0.90], [1.0, 0.10, 0.70]]
    eps = short_series(11, 10, reg, trans)
    vp = O.pack(reg, trans)
    expected = brute_loglik(eps, vp, 2, 1, 0, 1)
    assert fixed_loglik(eps, MSGARCH(), vp) == pytest.approx(expected, rel=RTOL)


def test_initial_variance_is_backcast():
    """Spec: Initial variances: arch's existing backcast value, for every regime.
    Spec: before the first observation, `eps^2` and `sigma2` are the backcast and the asymmetric term is 0.5 times the backcast.
    """
    eps = short_series(12, 10, REG2, P2)
    eps[:3] *= 4.0  # a large backcast
    vp = O.pack(REG2, P2)
    assert O.backcast(eps) == pytest.approx(GARCH().backcast(eps), rel=1e-14)
    expected = brute_loglik(eps, vp, 2, 1, 0, 1)
    assert fixed_loglik(eps, MSGARCH(), vp) == pytest.approx(expected, rel=RTOL)


@pytest.mark.parametrize(
    "p,o,q,params",
    [
        (1, 0, 1, [0.05, 0.08, 0.90]),
        (1, 1, 1, [0.05, 0.03, 0.08, 0.88]),
        (2, 0, 1, [0.05, 0.04, 0.04, 0.88]),
    ],
)
@pytest.mark.parametrize("dist", ["normal", "t", "skewt", "ged"])
def test_k1_equals_garch_likelihood(p, o, q, params, dist):
    """Spec: With k=1 the model must reproduce arch's existing GARCH(p,o,q) exactly (likelihood, parameters, forecasts)."""
    eps, _ = O.simulate(13, 500, [params], [[1.0]], p, o, q)
    dp = list(O.DISTRIBUTIONS[dist][1])
    g = ZeroMean(eps, volatility=GARCH(p=p, o=o, q=q), distribution=DIST[dist]())
    m = ZeroMean(eps, volatility=MSGARCH(k=1, p=p, o=o, q=q), distribution=DIST[dist]())
    expected = g.fix(params + dp).loglikelihood
    actual = m.fix(params + dp).loglikelihood
    assert actual == pytest.approx(expected, rel=1e-12)


def test_k1_conditional_volatility_equals_garch():
    """Spec: With k=1 the model must reproduce arch's existing GARCH(p,o,q) exactly"""
    params = [0.05, 0.03, 0.08, 0.88]
    eps, _ = O.simulate(14, 400, [params], [[1.0]], 1, 1, 1)
    g = ZeroMean(eps, volatility=GARCH(p=1, o=1, q=1)).fix(params)
    m = ZeroMean(eps, volatility=MSGARCH(k=1, p=1, o=1, q=1)).fix(params)
    np.testing.assert_allclose(
        np.asarray(m.conditional_volatility), np.asarray(g.conditional_volatility), rtol=1e-12
    )


def test_loglikelihood_is_sum_over_observations():
    """Spec: fix() works"""
    eps = short_series(15, 10, REG2, P2)
    vp = O.pack(REG2, P2)
    am = ZeroMean(eps, volatility=MSGARCH())
    res = am.fix(vp)
    assert np.isfinite(res.loglikelihood)
    assert res.loglikelihood == pytest.approx(brute_loglik(eps, vp, 2, 1, 0, 1), rel=RTOL)
