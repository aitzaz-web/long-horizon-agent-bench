"""Milestone 4: estimation.

Oracles: the reference solution's maximized log-likelihood on fixed datasets
(stored), the data-generating parameters of long simulated series with
tolerances from the reference's standard errors (stored), and the spec's
ordering and constraint rules.
"""

import numpy as np
import pytest

import _msoracle as O
from arch.univariate import MSGARCH, ConstantMean, StudentsT, ZeroMean

LLF_SLACK = 0.01

REG_A = [[0.05, 0.05, 0.90], [1.00, 0.10, 0.80]]
P_A = [[0.98, 0.02], [0.04, 0.96]]
REG_B = [[0.05, 0.03, 0.06, 0.88], [0.80, 0.08, 0.12, 0.70]]
P_B = [[0.97, 0.03], [0.05, 0.95]]
REG_C = [[0.10, 0.06, 0.88], [2.00, 0.15, 0.60]]
P_C = [[0.99, 0.01], [0.02, 0.98]]
REG_D = [[0.05, 0.05, 0.90], [0.50, 0.10, 0.80], [4.00, 0.15, 0.60]]
P_D = [[0.98, 0.015, 0.005], [0.02, 0.96, 0.02], [0.01, 0.03, 0.96]]

# Maximized log-likelihoods of the reference solution.
REFERENCE_LLF = {"A": -5049.652654746476, "B": -4391.072628798611, "D": -8307.369662230736}
# Standard errors of the reference estimates on dataset C (robust).
REFERENCE_SE_C = [
    0.017815154139300564,
    0.008960397065014261,
    0.013688060324993763,
    0.6816493044641401,
    0.027374497245515574,
    0.08998193144126815,
    0.001411447000206115,
    0.0034239208504495164,
]


def data(name):
    if name == "A":
        eps, _ = O.simulate(41, 2500, REG_A, P_A, 1, 0, 1)
        return ZeroMean(eps, volatility=MSGARCH())
    if name == "B":
        eps, _ = O.simulate(42, 2500, REG_B, P_B, 1, 1, 1, "t", [8.0])
        return ConstantMean(
            eps + 0.05, volatility=MSGARCH(k=2, p=1, o=1, q=1), distribution=StudentsT()
        )
    if name == "C":
        eps, _ = O.simulate(43, 8000, REG_C, P_C, 1, 0, 1)
        return ZeroMean(eps, volatility=MSGARCH())
    if name == "D":
        eps, _ = O.simulate(44, 4000, REG_D, P_D, 1, 0, 1)
        return ZeroMean(eps, volatility=MSGARCH(k=3))
    raise ValueError(name)


_FITS = {}


def fitted(name):
    if name not in _FITS:
        _FITS[name] = data(name).fit(disp="off")
    return _FITS[name]


def vol_params(res, model):
    names = model.volatility.parameter_names()
    return res.params[names].to_numpy()


def unconditional(regimes, p, o):
    pers = regimes[:, 1 : 1 + p].sum(1) + 0.5 * regimes[:, 1 + p : 1 + p + o].sum(1)
    pers += regimes[:, 1 + p + o :].sum(1)
    return regimes[:, 0] / (1.0 - pers)


@pytest.mark.parametrize("name", ["A", "B", "D"])
def test_loglikelihood_at_least_reference(name):
    """Spec: fit() must find the maximum of the likelihood: on the test datasets, its log-likelihood must be at least the best value found by the reference implementation minus 0.01."""
    res = fitted(name)
    assert res.loglikelihood >= REFERENCE_LLF[name] - LLF_SLACK


@pytest.mark.parametrize("name", ["A", "B", "D"])
def test_reported_loglikelihood_matches_parameters(name):
    """Spec: fix() works"""
    res = fitted(name)
    again = data(name).fix(res.params.to_numpy())
    assert again.loglikelihood == pytest.approx(res.loglikelihood, rel=1e-9)


def test_parameter_recovery_long_series():
    """Spec: fit() must find the maximum of the likelihood"""
    res = fitted("C")
    truth = O.pack(REG_C, P_C)
    se = np.asarray(REFERENCE_SE_C)
    # Two-sided 0.1% family-wise bound over all parameters (Bonferroni)
    z = O.z_bound(0.001, truth.shape[0])
    assert np.all(np.abs(res.params.to_numpy() - truth) <= z * se)


@pytest.mark.parametrize("name", ["A", "B", "C", "D"])
def test_regimes_ordered_by_unconditional_variance(name):
    """Spec: Label switching: after fitting (and in fix()), regimes are ordered by ascending unconditional variance omega/(1 - sum alpha - 0.5*sum gamma - sum beta), with P permuted consistently."""
    model = data(name)
    res = fitted(name)
    v = model.volatility
    regimes, _ = O.unpack(vol_params(res, model), v.k, v.p, v.o, v.q)
    uv = unconditional(regimes, v.p, v.o)
    assert np.all(np.diff(uv) > 0)


@pytest.mark.parametrize("name", ["A", "B", "C", "D"])
def test_constraints_respected(name):
    """Spec: Constraints during fitting: all variance parameters >= 0, transition probabilities >= 0 with each row's free entries summing to <= 1, and each regime alpha + beta + 0.5*gamma (summed over lags) < 1.
    Spec: Constraint checks allow 1e-8 for the optimizer's feasibility tolerance.
    """
    model = data(name)
    res = fitted(name)
    v = model.volatility
    regimes, trans = O.unpack(vol_params(res, model), v.k, v.p, v.o, v.q)
    # SLSQP satisfies inequality constraints to about 1e-10; 1e-8 is slack
    # for that only.
    tol = 1e-8
    assert np.all(regimes >= -tol)
    assert np.all(trans[:, :-1] >= -tol)
    assert np.all(trans[:, :-1].sum(1) <= 1 + tol)
    p, o = v.p, v.o
    pers = regimes[:, 1 : 1 + p].sum(1) + 0.5 * regimes[:, 1 + p : 1 + p + o].sum(1)
    pers += regimes[:, 1 + p + o :].sum(1)
    assert np.all(pers < 1 + tol)


def test_fit_on_reversed_starting_values_is_reordered():
    """Spec: Label switching: after fitting (and in fix()), regimes are ordered by ascending unconditional variance"""
    model = data("A")
    truth = O.pack(REG_A, P_A)
    regimes, trans = O.unpack(truth, 2, 1, 0, 1)
    order = [1, 0]
    swapped = O.pack(regimes[order], trans[np.ix_(order, order)])
    res = model.fit(starting_values=swapped, disp="off")
    reg_hat, _ = O.unpack(res.params.to_numpy(), 2, 1, 0, 1)
    assert unconditional(reg_hat, 1, 0)[0] < unconditional(reg_hat, 1, 0)[1]
    assert res.loglikelihood >= REFERENCE_LLF["A"] - LLF_SLACK


def test_fix_orders_regimes_and_permutes_transitions():
    """Spec: Label switching: after fitting (and in fix()), regimes are ordered by ascending unconditional variance omega/(1 - sum alpha - 0.5*sum gamma - sum beta), with P permuted consistently.
    Spec: `fix()` accepts the regimes in any order and returns a result whose `params` are ordered.
    """
    model = data("D")
    truth = O.pack(REG_D, P_D)
    regimes, trans = O.unpack(truth, 3, 1, 0, 1)
    order = [2, 0, 1]
    shuffled = O.pack(regimes[order], trans[np.ix_(order, order)])
    res = model.fix(shuffled)
    np.testing.assert_allclose(res.params.to_numpy(), truth, rtol=1e-12, atol=1e-15)
    assert res.loglikelihood == pytest.approx(model.fix(truth).loglikelihood, rel=1e-12)


def test_fix_ordering_moves_probability_columns():
    """Spec: Label switching: after fitting (and in fix()), regimes are ordered"""
    model = data("A")
    truth = O.pack(REG_A, P_A)
    regimes, trans = O.unpack(truth, 2, 1, 0, 1)
    swapped = O.pack(regimes[[1, 0]], trans[np.ix_([1, 0], [1, 0])])
    a = model.fix(truth)
    b = model.fix(swapped)
    np.testing.assert_allclose(
        b.filtered_probabilities.to_numpy(), a.filtered_probabilities.to_numpy(), atol=1e-12
    )


def test_order_uses_unconditional_variance_not_omega():
    """Spec: Label switching: after fitting (and in fix()), regimes are ordered by ascending unconditional variance omega/(1 - sum alpha - 0.5*sum gamma - sum beta), with P permuted consistently."""
    model = data("A")
    # Regime 0 has the larger omega but the smaller unconditional variance
    # (0.3 / 0.3 = 1.0 versus 0.1 / 0.05 = 2.0), so this order is already right.
    regimes = np.array([[0.30, 0.10, 0.60], [0.10, 0.05, 0.90]])
    trans = np.array([[0.9, 0.1], [0.2, 0.8]])
    ordered = O.pack(regimes, trans)
    np.testing.assert_allclose(model.fix(ordered).params.to_numpy(), ordered, rtol=1e-12)
    swapped = O.pack(regimes[[1, 0]], trans[np.ix_([1, 0], [1, 0])])
    np.testing.assert_allclose(model.fix(swapped).params.to_numpy(), ordered, rtol=1e-12)


def test_unit_persistence_sorts_last():
    """Spec: A regime whose persistence is 1 or more has an infinite unconditional variance."""
    model = data("A")
    # Regime 0: persistence exactly 1 (0.5 + 0.5), tiny omega; regime 1:
    # unconditional variance 5. The unit-persistence regime must come last.
    regimes = np.array([[0.10, 0.50, 0.50], [1.00, 0.10, 0.70]])
    trans = np.array([[0.9, 0.1], [0.2, 0.8]])
    res = model.fix(O.pack(regimes, trans))
    expected = O.pack(regimes[[1, 0]], trans[np.ix_([1, 0], [1, 0])])
    np.testing.assert_allclose(res.params.to_numpy(), expected, rtol=1e-12)


def test_ties_broken_by_omega():
    """Spec: Ties are broken by omega."""
    model = data("A")
    # Exactly the same unconditional variance (1.0, exact in binary floating
    # point) in both regimes, different omega.
    regimes = np.array([[0.50, 0.25, 0.25], [0.25, 0.50, 0.25]])
    trans = np.array([[0.9, 0.1], [0.2, 0.8]])
    res = model.fix(O.pack(regimes, trans))
    expected = O.pack(regimes[[1, 0]], trans[np.ix_([1, 0], [1, 0])])
    np.testing.assert_allclose(res.params.to_numpy(), expected, rtol=1e-12)


def test_k1_fit_equals_garch():
    """Spec: With k=1 the model must reproduce arch's existing GARCH(p,o,q) exactly (likelihood, parameters, forecasts)."""
    from arch.univariate import GARCH

    eps, _ = O.simulate(45, 2000, [[0.05, 0.03, 0.08, 0.88]], [[1.0]], 1, 1, 1)
    g = ConstantMean(eps, volatility=GARCH(p=1, o=1, q=1)).fit(disp="off")
    m = ConstantMean(eps, volatility=MSGARCH(k=1, p=1, o=1, q=1)).fit(disp="off")
    assert m.loglikelihood == pytest.approx(g.loglikelihood, abs=1e-6)
    # Agreement to a small fraction of a standard error
    se = g.std_err.to_numpy()
    assert np.all(np.abs(m.params.to_numpy() - g.params.to_numpy()) <= 0.05 * se)
