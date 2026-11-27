"""Benchmark workloads and fresh random inputs (shared by every worker).

Imported by worker processes of both implementations (the starting one and the
candidate), so the same seed gives the same data and parameters in both.
"""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'hidden'))


class _Oracle:
    """The hidden tests' oracle module, imported on first use (it imports arch)."""

    def __getattr__(self, name):
        import _msoracle
        return getattr(_msoracle, name)


O = _Oracle()

NOBS = 5000
MU = 0.1
# Data-generating regimes (omega, alpha, beta) and transition matrices.
DESIGNS = {
    2: ([[0.05, 0.05, 0.90], [1.00, 0.10, 0.80]],
        [[0.98, 0.02], [0.04, 0.96]]),
    3: ([[0.02, 0.04, 0.93], [0.30, 0.08, 0.85], [3.00, 0.12, 0.70]],
        [[0.99, 0.007, 0.003], [0.01, 0.98, 0.01], [0.005, 0.015, 0.98]]),
}
SKEWT = (8.0, -0.1)          # (eta, lambda) used for the skewed-t parameters
T_DATA_DF = 8.0              # skewed-t workloads use standardized t(8) data
LL_CALLS = 10                # fix() calls per log-likelihood repetition

WORKLOADS = [f'{kind}_k{k}_{dist}' for kind in ('loglik', 'fit')
             for k in (2, 3) for dist in ('normal', 'skewstudent')]


def parse(name):
    kind, k, dist = name.split('_')
    return kind, int(k[1:]), dist


def data(k, dist, seed, nobs=NOBS):
    regimes, trans = DESIGNS[k]
    if dist == 'normal':
        eps, _ = O.simulate(seed, nobs, regimes, trans, 1, 0, 1)
    else:
        eps, _ = O.simulate(seed, nobs, regimes, trans, 1, 0, 1, dist='t',
                            dist_params=(T_DATA_DF,))
    return eps + MU


def true_params(k, dist):
    regimes, trans = DESIGNS[k]
    vp = O.pack(np.asarray(regimes, float), np.asarray(trans, float))
    dp = [] if dist == 'normal' else list(SKEWT)
    return np.concatenate([[MU], vp, dp])


def ll_params(k, dist, seed, n=LL_CALLS):
    """n feasible parameter vectors around the data-generating values."""
    rng = np.random.default_rng([seed, 7])
    base = true_params(k, dist)
    out = []
    for _ in range(n):
        p = base.copy()
        p[0] += rng.normal(0, 0.02)
        for j in range(k):                      # omega of each regime
            p[1 + 3 * j] *= rng.uniform(0.8, 1.25)
        if dist != 'normal':
            p[-2] = rng.uniform(6.0, 10.0)
            p[-1] = rng.uniform(-0.2, 0.2)
        out.append(p)
    return out


def model(y, k, dist):
    from arch.univariate import MSGARCH, ConstantMean, Normal, SkewStudent
    d = Normal() if dist == 'normal' else SkewStudent()
    return ConstantMean(y, volatility=MSGARCH(k=k, p=1, o=0, q=1), distribution=d)
