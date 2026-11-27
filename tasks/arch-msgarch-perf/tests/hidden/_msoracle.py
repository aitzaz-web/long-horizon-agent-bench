"""Independent oracles for the MS-GARCH hidden tests (not a test module).

Nothing here uses the code under test except arch's pre-existing
distributions (for standardized log-densities) and GARCH (for cross-checks).
"""

import itertools
import math

import numpy as np
from scipy import integrate, stats
from scipy.special import logsumexp

from arch.univariate import (
    GeneralizedError,
    Normal,
    SkewStudent,
    StudentsT,
)

DISTRIBUTIONS = {
    "normal": (Normal, []),
    "t": (StudentsT, [7.0]),
    "skewt": (SkewStudent, [6.0, -0.3]),
    "ged": (GeneralizedError, [1.5]),
}


# ------------------------------------------------------------------ params
def names(k, p, o, q):
    base = ["omega"] + [f"alpha[{i + 1}]" for i in range(p)]
    base += [f"gamma[{i + 1}]" for i in range(o)]
    base += [f"beta[{i + 1}]" for i in range(q)]
    out = [f"{n}.r{j}" for j in range(k) for n in base]
    out += [f"p.r{a}->r{b}" for a in range(k) for b in range(k - 1)]
    return out


def pack(regimes, trans):
    """Volatility parameter vector in the specified order."""
    regimes = np.asarray(regimes, dtype=float)
    trans = np.asarray(trans, dtype=float)
    return np.concatenate([regimes.ravel(), trans[:, :-1].ravel()])


def unpack(vp, k, p, o, q):
    size = 1 + p + o + q
    vp = np.asarray(vp, dtype=float)
    regimes = vp[: k * size].reshape(k, size)
    free = vp[k * size :].reshape(k, k - 1)
    trans = np.empty((k, k))
    trans[:, :-1] = free
    trans[:, -1] = 1.0 - free.sum(1)
    return regimes, trans


def stationary(trans):
    k = trans.shape[0]
    vals, vecs = np.linalg.eig(trans.T)
    i = int(np.argmin(np.abs(vals - 1.0)))
    pi = np.real(vecs[:, i])
    return pi / pi.sum()


# --------------------------------------------------------------- variances
def backcast(eps):
    """arch's GARCH backcast: EWMA(0.94) weighted mean of the first 75 squares."""
    eps = np.asarray(eps, dtype=float)
    tau = min(75, eps.shape[0])
    w = 0.94 ** np.arange(tau)
    w = w / w.sum()
    return float(np.sum(eps[:tau] ** 2 * w))


def regime_variances(eps, regimes, p, o, q, bc):
    """sigma2[t, j] by plain recursion, arch's GARCH pre-sample conventions."""
    eps = [float(e) for e in eps]
    nobs, k = len(eps), len(regimes)
    out = np.empty((nobs + 1, k))
    for j in range(k):
        par = [float(v) for v in regimes[j]]
        s2 = []
        for t in range(nobs + 1):
            v = par[0]
            for i in range(p):
                v += par[1 + i] * (eps[t - 1 - i] ** 2 if t - 1 - i >= 0 else bc)
            for i in range(o):
                if t - 1 - i >= 0:
                    e = eps[t - 1 - i]
                    v += par[1 + p + i] * (e * e if e < 0 else 0.0)
                else:
                    v += par[1 + p + i] * 0.5 * bc
            for i in range(q):
                v += par[1 + p + o + i] * (s2[t - 1 - i] if t - 1 - i >= 0 else bc)
            s2.append(v)
        out[:, j] = s2
    return out  # row nobs is the one-step-ahead variance


def log_densities(dist, dist_params, eps, sigma2):
    cls, _ = DISTRIBUTIONS[dist]
    d = cls()
    eps = np.asarray(eps, dtype=float)
    return np.column_stack(
        [
            d.loglikelihood(np.asarray(dist_params, dtype=float), eps, sigma2[:, j], True)
            for j in range(sigma2.shape[1])
        ]
    )


# ------------------------------------------------------------ brute force
def brute_force(logdens, trans):
    """Exact likelihood and regime marginals by enumerating every regime path.

    Returns (loglik, predicted, filtered, smoothed); predicted[t] is
    Pr(s_t | F_{t-1}), filtered[t] is Pr(s_t | F_t), smoothed[t] is Pr(s_t | F_T).
    """
    nobs, k = logdens.shape
    logp = np.log(trans)
    logpi = np.log(stationary(trans))
    filtered = np.empty((nobs, k))
    predicted = np.empty((nobs, k))
    loglik = None
    for t in range(nobs):
        # Prefix paths s_0..s_t
        w_f = np.full(k, -np.inf)
        w_p = np.full(k, -np.inf)
        for path in itertools.product(range(k), repeat=t + 1):
            lw = logpi[path[0]] + sum(
                logp[path[u - 1], path[u]] for u in range(1, t + 1)
            )
            lw_prev = lw + sum(logdens[u, path[u]] for u in range(t))
            w_p[path[-1]] = np.logaddexp(w_p[path[-1]], lw_prev)
            w_f[path[-1]] = np.logaddexp(w_f[path[-1]], lw_prev + logdens[t, path[-1]])
        predicted[t] = np.exp(w_p - logsumexp(w_p))
        filtered[t] = np.exp(w_f - logsumexp(w_f))
        if t == nobs - 1:
            loglik = float(logsumexp(w_f))
    smoothed = np.full((nobs, k), -np.inf)
    for path in itertools.product(range(k), repeat=nobs):
        lw = logpi[path[0]] + logdens[0, path[0]]
        for u in range(1, nobs):
            lw += logp[path[u - 1], path[u]] + logdens[u, path[u]]
        for u in range(nobs):
            smoothed[u, path[u]] = np.logaddexp(smoothed[u, path[u]], lw)
    smoothed = np.exp(smoothed - logsumexp(smoothed, axis=1, keepdims=True))
    return loglik, predicted, filtered, smoothed


def log_filter(logdens, trans):
    """Forward algorithm entirely in log space (no scaling tricks).

    Returns (loglik, predicted, filtered).
    """
    nobs, k = logdens.shape
    logp = np.log(trans)
    la = np.log(stationary(trans))
    predicted = np.empty((nobs, k))
    filtered = np.empty((nobs, k))
    total = 0.0
    for t in range(nobs):
        predicted[t] = np.exp(la)
        joint = la + logdens[t]
        c = logsumexp(joint)
        total += c
        lf = joint - c
        filtered[t] = np.exp(lf)
        la = logsumexp(lf[:, None] + logp, axis=0)
    return total, predicted, filtered


def smooth(filtered, predicted, trans):
    """Kim smoother (reference formula, for long series)."""
    nobs, k = filtered.shape
    out = np.empty_like(filtered)
    out[-1] = filtered[-1]
    for t in range(nobs - 2, -1, -1):
        out[t] = filtered[t] * (trans @ (out[t + 1] / predicted[t + 1]))
        out[t] /= out[t].sum()
    return out


def ols_backcast(y, x=None):
    """arch's backcast as the models compute it: from the residuals at the mean
    model's starting values, which are the OLS estimates (x: regressors incl.
    constant; None for a zero mean)."""
    y = np.asarray(y, dtype=float)
    if x is None:
        return backcast(y)
    x = np.asarray(x, dtype=float)
    beta = np.linalg.lstsq(x, y, rcond=None)[0]
    return backcast(y - x @ beta)


def model_inference(eps, vp, k, p, o, q, dist="normal", dist_params=(), bc=None):
    """Everything about a fixed model: loglik, probabilities, variances.

    bc: the backcast; by default that of a zero-mean model on eps.
    """
    regimes, trans = unpack(vp, k, p, o, q)
    bc = backcast(eps) if bc is None else bc
    s2 = regime_variances(eps, regimes, p, o, q, bc)
    ld = log_densities(dist, dist_params, eps, s2[:-1])
    loglik, pred, filt = log_filter(ld, trans)
    return {
        "loglik": loglik,
        "predicted": pred,
        "filtered": filt,
        "smoothed": smooth(filt, pred, trans),
        "variances": s2[:-1],
        "next_variances": s2[-1],
        "regimes": regimes,
        "trans": trans,
        "backcast": bc,
        "logdens": ld,
    }


# -------------------------------------------------------------- forecasts
def kappa(dist, dist_params):
    """E[z^2 1{z<0}] by numerical integration of the standardized density."""
    if dist in ("normal", "t", "ged"):
        return 0.5
    cls, _ = DISTRIBUTIONS[dist]
    d = cls()
    par = np.asarray(dist_params, dtype=float)

    def f(z):
        return z * z * math.exp(
            float(d.loglikelihood(par, np.array([z]), np.array([1.0]), True)[0])
        )

    val, _ = integrate.quad(f, -np.inf, 0.0, epsabs=1e-13, epsrel=1e-12)
    return val


def path_forecast(eps, info, p, o, q, horizon, kap):
    """E[eps_{T+h}^2 | F_T], h = 1..horizon, by enumerating regime paths.

    Conditional on a path s_T..s_{T+h} the variance recursions are linear, so
    the conditional expectation is computed exactly for each path and weighted
    by its probability. Independent of the joint-moment recursion.
    """
    eps = np.asarray(eps, dtype=float)
    regimes, trans = info["regimes"], info["trans"]
    k = trans.shape[0]
    nobs = eps.shape[0]
    bc = info["backcast"]
    xi = info["filtered"][-1]
    m = max(p, o, q)
    hist_e2 = [eps[nobs - 1 - i] ** 2 if nobs - 1 - i >= 0 else bc for i in range(m)]
    hist_a2 = [
        (eps[nobs - 1 - i] ** 2 * (eps[nobs - 1 - i] < 0)) if nobs - 1 - i >= 0 else kap * bc
        for i in range(m)
    ]
    hist_s2 = [
        info["variances"][nobs - 1 - i] if nobs - 1 - i >= 0 else np.full(k, bc)
        for i in range(m)
    ]
    out = np.zeros(horizon)
    for path in itertools.product(range(k), repeat=horizon + 1):
        w = xi[path[0]]
        for u in range(1, horizon + 1):
            w *= trans[path[u - 1], path[u]]
        if w == 0.0:
            continue
        # Lists newest first: E[eps^2], E[eps^2 1{eps<0}], E[sigma2 vector]
        e2 = list(hist_e2)
        a2 = list(hist_a2)
        s2 = [np.asarray(v, dtype=float) for v in hist_s2]
        for h in range(1, horizon + 1):
            if h == 1:
                nxt = np.asarray(info["next_variances"], dtype=float)
            else:
                nxt = regimes[:, 0].copy()
                for i in range(p):
                    nxt = nxt + regimes[:, 1 + i] * e2[i]
                for i in range(o):
                    nxt = nxt + regimes[:, 1 + p + i] * a2[i]
                for i in range(q):
                    nxt = nxt + regimes[:, 1 + p + o + i] * s2[i]
            s = path[h]
            ee = nxt[s]
            out[h - 1] += w * ee
            e2.insert(0, ee)
            a2.insert(0, kap * ee)
            s2.insert(0, nxt)
    return out


def mc_forecast(eps, info, p, o, q, horizon, draw, nsim, seed):
    """Monte Carlo E[eps_{T+h}^2 | F_T]: mean and standard error per horizon."""
    rng = np.random.default_rng(seed)
    eps = np.asarray(eps, dtype=float)
    regimes, trans = info["regimes"], info["trans"]
    k = trans.shape[0]
    nobs = eps.shape[0]
    bc = info["backcast"]
    m = max(p, o, q)
    xi = info["filtered"][-1]
    state = (rng.random(nsim)[:, None] > np.cumsum(xi)).sum(1)
    state = np.minimum(state, k - 1)
    cum = np.cumsum(trans, axis=1)
    e_hist = [np.full(nsim, eps[nobs - 1 - i]) if nobs - 1 - i >= 0 else None for i in range(m)]
    s_hist = [
        np.tile(info["variances"][nobs - 1 - i], (nsim, 1)) if nobs - 1 - i >= 0
        else np.full((nsim, k), bc) for i in range(m)
    ]
    sq = []
    for h in range(1, horizon + 1):
        if h == 1:
            nxt = np.tile(info["next_variances"], (nsim, 1))
        else:
            nxt = np.tile(regimes[:, 0], (nsim, 1))
            for i in range(p):
                e = e_hist[i]
                e2 = np.full(nsim, bc) if e is None else e**2
                nxt += regimes[None, :, 1 + i] * e2[:, None]
            for i in range(o):
                e = e_hist[i]
                a2 = np.full(nsim, 0.5 * bc) if e is None else e**2 * (e < 0)
                nxt += regimes[None, :, 1 + p + i] * a2[:, None]
            for i in range(q):
                nxt += regimes[None, :, 1 + p + o + i] * s_hist[i]
        u = rng.random(nsim)
        state = np.minimum((u[:, None] > cum[state]).sum(1), k - 1)
        z = draw(rng, nsim)
        e = np.sqrt(nxt[np.arange(nsim), state]) * z
        sq.append(e**2)
        e_hist.insert(0, e)
        s_hist.insert(0, nxt)
    sq = np.array(sq)
    return sq.mean(1), sq.std(1, ddof=1) / np.sqrt(nsim)


def draw_normal(rng, n):
    return rng.standard_normal(n)


def draw_skewt(eta, lam):
    """Standardized Hansen skew-t draws by inversion of arch's (existing) ppf."""
    d = SkewStudent()

    def draw(rng, n):
        return d.ppf(rng.random(n), [eta, lam])

    return draw


# -------------------------------------------------------------- simulation
def simulate(seed, nobs, regimes, trans, p, o, q, dist="normal", dist_params=(), burn=500):
    """Simulate MS-GARCH residuals (test-side data generator)."""
    rng = np.random.default_rng(seed)
    regimes = np.asarray(regimes, dtype=float)
    trans = np.asarray(trans, dtype=float)
    k = trans.shape[0]
    total = nobs + burn
    if dist == "normal":
        z = rng.standard_normal(total)
    elif dist == "t":
        nu = dist_params[0]
        z = rng.standard_t(nu, total) * np.sqrt((nu - 2) / nu)
    else:
        raise ValueError(dist)
    pi = stationary(trans)
    cum = np.cumsum(trans, axis=1)
    s = np.empty(total, dtype=int)
    s[0] = min(int(np.searchsorted(np.cumsum(pi), rng.random(), side="right")), k - 1)
    for t in range(1, total):
        s[t] = min(int(np.searchsorted(cum[s[t - 1]], rng.random(), side="right")), k - 1)
    m = max(p, o, q)
    pers = regimes[:, 1 : 1 + p].sum(1) + 0.5 * regimes[:, 1 + p : 1 + p + o].sum(1)
    pers += regimes[:, 1 + p + o :].sum(1)
    s2 = np.zeros((total, k))
    s2[:m] = regimes[:, 0] / (1 - pers)
    e = np.zeros(total)
    for t in range(m):
        e[t] = np.sqrt(s2[t, s[t]]) * z[t]
    for t in range(m, total):
        v = regimes[:, 0].copy()
        for i in range(p):
            v += regimes[:, 1 + i] * e[t - 1 - i] ** 2
        for i in range(o):
            v += regimes[:, 1 + p + i] * e[t - 1 - i] ** 2 * (e[t - 1 - i] < 0)
        for i in range(q):
            v += regimes[:, 1 + p + o + i] * s2[t - 1 - i]
        s2[t] = v
        e[t] = np.sqrt(v[s[t]]) * z[t]
    return e[burn:], s[burn:]


def z_bound(alpha, m):
    """Two-sided normal critical value for m simultaneous comparisons."""
    return float(stats.norm.ppf(1.0 - alpha / (2.0 * m)))
