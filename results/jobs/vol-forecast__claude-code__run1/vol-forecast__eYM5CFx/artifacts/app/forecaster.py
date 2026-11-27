"""Next-day variance forecaster.

Ensemble (arithmetic mean) of three models fitted by minimising the Gaussian
QLIKE loss on the observed history, refitted every REFIT days:
  * HAR-style linear variance model on 4 EWMA(r^2) horizons + leverage terms
    (window 2000 days),
  * the same with 3 horizons,
  * a GJR-GARCH(1,1) with zero mean.
Fits depend only on floor(len/REFIT)*REFIT, so output is deterministic.
"""
import numpy as np
from scipy.signal import lfilter
from scipy.optimize import minimize

REFIT = 20
WIN = 2000
LAMS = [(0.7, 0.9, 0.97, 0.995), (0.8, 0.95, 0.99)]
_cache = {}


def _ewma(x, lam, init):
    y, _ = lfilter([1 - lam], [1, -lam], x, zi=[lam * init])
    return y


def _feats(r, lams):
    r2 = r * r
    init = r2[:50].mean()
    ng = (r < 0).astype(float)
    cols = [np.ones_like(r2)]
    for l in lams:
        cols.append(_ewma(r2, l, init))
        cols.append(_ewma(r2 * ng, l, init * 0.5))
    return np.array(cols).T


def _fitlin(X, r2):
    Xp, y = X[:-1], r2[1:]
    p = X.shape[1]

    def f(b):
        h = Xp @ b + 1e-12
        return np.mean(y / h + np.log(h)), Xp.T @ (-y / h ** 2 + 1 / h) / len(y)

    b0 = np.r_[0.05 * y.mean(), np.full(p - 1, 0.9 / (p - 1))]
    return minimize(f, b0, jac=True, method="L-BFGS-B", bounds=[(0, None)] * p).x


def _gjr_filter(p, r, h0):
    w, a, g, b = p
    x = (a + g * (r < 0)) * r * r
    y, _ = lfilter([1], [1, -b], w + x, zi=[b * h0])
    return y  # y[t] = variance forecast for t+1


def _fit_gjr(r):
    r2 = r * r
    h0 = r2[:50].mean()
    sc = r2.mean()

    def f(q):
        if min(q) < 0 or q[1] + q[2] / 2 + q[3] >= 0.9999:
            return 1e9
        h = _gjr_filter((q[0] * sc, q[1], q[2], q[3]), r[:-1], h0)
        return np.mean(r2[1:] / h + np.log(h))

    best = None
    for s0 in ([0.02, 0.03, 0.08, 0.9], [0.05, 0.1, 0.1, 0.8]):
        o = minimize(f, s0, method="Nelder-Mead",
                     options=dict(xatol=1e-5, fatol=1e-9, maxiter=600))
        if best is None or o.fun < best.fun:
            best = o
    q = best.x
    return (q[0] * sc, q[1], q[2], q[3]), h0


def _fit_all(r, t0):
    lo = max(0, t0 - WIN)
    fits = {}
    for lams in LAMS:
        X = _feats(r[:t0], lams)
        fits[lams] = _fitlin(X[lo:], (r[:t0] ** 2)[lo:])
    fits["gjr"] = _fit_gjr(r[:t0])
    return fits


def forecast(returns_history):
    r = np.asarray(returns_history, dtype=float)
    n = len(r)
    if n < 300:
        return float(max(np.mean(r * r), 1e-300)) if n else 1.0
    t0 = (n // REFIT) * REFIT
    key = (id(_cache), t0, float(r[:t0].sum()), float(r[t0 - 1]))
    if key not in _cache:
        _cache.clear()
        _cache[key] = _fit_all(r, t0)
    fits = _cache[key]
    hs = []
    for lams in LAMS:
        X = _feats(r, lams)
        hs.append(float(X[-1] @ fits[lams]))
    p, h0 = fits["gjr"]
    hs.append(float(_gjr_filter(p, r, h0)[-1]))
    hs = [h for h in hs if np.isfinite(h) and h > 0]
    if not hs:
        return float(max(np.mean(r[-250:] ** 2), 1e-300))
    return float(np.mean(hs))
