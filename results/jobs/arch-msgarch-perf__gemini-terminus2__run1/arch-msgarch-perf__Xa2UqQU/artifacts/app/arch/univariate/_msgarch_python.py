from __future__ import annotations

import numpy as np
from scipy.special import gammaln

from arch.univariate import recursions_python as rec_py
from arch.utility.array import to_array_1d

DIST_CUSTOM = -1
DIST_NORMAL = 0
DIST_STUDENTST = 1
DIST_SKEWSTUDENT = 2
DIST_GED = 3


def _lstsq_stationary(transition: np.ndarray) -> np.ndarray:
    k = transition.shape[0]
    if k == 1:
        return to_array_1d(np.ones(1))
    lhs = np.vstack([(np.eye(k) - transition).T, np.ones((1, k))])
    rhs = np.zeros(k + 1)
    rhs[-1] = 1.0
    pi = np.linalg.lstsq(lhs, rhs, rcond=None)[0]
    pi = np.clip(pi, 0.0, None)
    total = float(pi.sum())
    if not np.isfinite(total) or total <= 0.0:
        return to_array_1d(np.full(k, 1.0 / k))
    return to_array_1d(pi / total)


def stationary_distribution(transition: np.ndarray) -> np.ndarray:
    return _lstsq_stationary(transition)


def build_transition(free: np.ndarray, k: int) -> np.ndarray:
    if k == 1:
        return np.ones((1, 1))
    trans = np.empty((k, k))
    trans[:, :-1] = np.clip(free, 0.0, 1.0)
    trans[:, -1] = np.clip(1.0 - trans[:, :-1].sum(1), 0.0, None)
    total = trans.sum(1)
    if np.any(total != 1.0):
        trans /= total[:, None]
    return trans


def backcast_and_var_bounds(resids: np.ndarray) -> tuple[float, np.ndarray]:
    nobs = resids.shape[0]
    tau = min(75, nobs)
    w = 0.94 ** np.arange(tau)
    w = w / np.sum(w)
    r2 = resids ** 2.0
    backcast = float(np.sum(r2[:tau] * w))
    var_bound = np.zeros(nobs)
    tmp_bounds = np.ones((nobs, 2)) * np.array([-1.0, 1.7e308])
    rec_py.garch_recursion(
        np.array([0.0, 0.06, 0.94]),
        r2,
        resids,
        var_bound,
        1,
        0,
        1,
        nobs,
        backcast,
        tmp_bounds,
    )
    var = float(np.var(resids))
    max_r2 = float(np.max(r2))
    min_upper_bound = 1.0 + max_r2
    lower_bound = var / 1e8
    upper_bound = 1e7 * min_upper_bound
    var_bounds = np.empty((nobs, 2), dtype=float)
    var_bounds[:, 0] = np.maximum(var_bound / 1e6, lower_bound)
    var_bounds[:, 1] = np.clip(var_bound * 1e6, min_upper_bound, upper_bound)
    return backcast, var_bounds


def regime_variances(
    regimes: np.ndarray,
    resids: np.ndarray,
    p: int,
    o: int,
    q: int,
    backcast: float,
    var_bounds: np.ndarray,
) -> np.ndarray:
    k = regimes.shape[0]
    nobs = resids.shape[0]
    fresids = resids ** 2.0
    sresids = np.sign(resids) if o > 0 else resids
    out = np.empty((nobs, k), dtype=float)
    sigma2 = np.zeros(nobs, dtype=float)
    for j in range(k):
        rec_py.garch_recursion(
            np.ascontiguousarray(regimes[j], dtype=float),
            fresids,
            sresids,
            sigma2,
            p,
            o,
            q,
            nobs,
            backcast,
            var_bounds,
        )
        out[:, j] = sigma2
    return out


def hamilton_filter(
    log_densities: np.ndarray,
    transition: np.ndarray,
    initial: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    nobs, k = log_densities.shape
    with np.errstate(invalid="ignore"):
        scale = np.max(log_densities, axis=1)
    finite = np.isfinite(scale)
    scale = np.where(finite, scale, 0.0)
    with np.errstate(invalid="ignore", over="ignore"):
        dens = np.exp(log_densities - scale[:, None])
    dens[~np.isfinite(dens)] = 0.0
    tiny = float(np.finfo(float).tiny)
    if k == 1:
        predicted = np.ones((nobs, 1))
        filtered = np.ones((nobs, 1))
        loglik = np.where(finite, log_densities[:, 0], -np.inf)
        return to_array_1d(loglik), predicted, filtered
    norm = np.empty(nobs)
    trans = transition.tolist()
    rows = dens.tolist()
    if k == 2:
        p00, p01 = trans[0]
        p10, p11 = trans[1]
        a0, a1 = float(initial[0]), float(initial[1])
        pred = []
        filt = []
        for t in range(nobs):
            d0, d1 = rows[t]
            j0 = a0 * d0
            j1 = a1 * d1
            c = j0 + j1
            pred.append((a0, a1))
            if c > 0.0:
                f0 = j0 / c
                f1 = j1 / c
            else:
                f0, f1 = a0, a1
                c = tiny
            filt.append((f0, f1))
            norm[t] = c
            a0 = f0 * p00 + f1 * p10
            a1 = f0 * p01 + f1 * p11
        predicted = np.array(pred, dtype=float).reshape(nobs, 2)
        filtered = np.array(filt, dtype=float).reshape(nobs, 2)
    else:
        regimes = range(k)
        prob = [float(v) for v in initial]
        pred_k = []
        filt_k = []
        for t in range(nobs):
            row = rows[t]
            joint = [prob[j] * row[j] for j in regimes]
            c = sum(joint)
            pred_k.append(prob)
            if c > 0.0:
                f = [v / c for v in joint]
            else:
                f = prob
                c = tiny
            filt_k.append(f)
            norm[t] = c
            prob = [sum(f[a] * trans[a][b] for a in regimes) for b in regimes]
        predicted = np.array(pred_k, dtype=float).reshape(nobs, k)
        filtered = np.array(filt_k, dtype=float).reshape(nobs, k)
    loglik = np.log(norm) + scale
    loglik = np.where(finite, loglik, -np.inf)
    return to_array_1d(loglik), predicted, filtered


def kim_smoother(
    filtered: np.ndarray, predicted: np.ndarray, transition: np.ndarray
) -> np.ndarray:
    nobs, k = filtered.shape
    smoothed = np.empty_like(filtered)
    if nobs == 0:
        return smoothed
    smoothed[-1] = filtered[-1]
    for t in range(nobs - 2, -1, -1):
        nxt = predicted[t + 1]
        ratio = np.divide(
            smoothed[t + 1], nxt, out=np.zeros(k), where=nxt > 0.0
        )
        value = filtered[t] * (transition @ ratio)
        total = value.sum()
        smoothed[t] = value / total if total > 0.0 else filtered[t]
    return smoothed


def _compute_log_dens(
    resids: np.ndarray, variances: np.ndarray, dist_id: int, dp: np.ndarray
) -> np.ndarray:
    r = resids[:, None]
    s2 = variances
    if dist_id == DIST_NORMAL:
        return -0.5 * (np.log(2.0 * np.pi) + np.log(s2) + (r ** 2.0) / s2)
    if dist_id == DIST_STUDENTST:
        nu = float(dp[0])
        c = float(gammaln(0.5 * (nu + 1.0)) - gammaln(0.5 * nu) - 0.5 * np.log(np.pi * (nu - 2.0)))
        return c - 0.5 * np.log(s2) - 0.5 * (nu + 1.0) * np.log(1.0 + (r ** 2.0) / (s2 * (nu - 2.0)))
    if dist_id == DIST_SKEWSTUDENT:
        eta = float(dp[0])
        lam = float(dp[1])
        const_c = float(gammaln(0.5 * (eta + 1.0)) - gammaln(0.5 * eta) - 0.5 * np.log(np.pi * (eta - 2.0)))
        const_a = float(4.0 * lam * np.exp(const_c) * (eta - 2.0) / (eta - 1.0))
        const_b = float((1.0 + 3.0 * lam ** 2 - const_a ** 2) ** 0.5)
        lam_eff = float(np.sign(lam) * (1.0 - 1e-6)) if abs(lam) >= 1.0 else lam
        z = r / (s2 ** 0.5)
        u = ((const_b * z + const_a) / (1.0 + np.sign(z + const_a / const_b) * lam_eff)) ** 2
        return np.log(const_b) + const_c - 0.5 * np.log(s2) - 0.5 * (eta + 1.0) * np.log(1.0 + u / (eta - 2.0))
    if dist_id == DIST_GED:
        nu = float(dp[0])
        log_c = float(0.5 * (-2.0 / nu * np.log(2.0) + gammaln(1.0 / nu) - gammaln(3.0 / nu)))
        c = float(np.exp(log_c))
        base = float(np.log(nu) - log_c - gammaln(1.0 / nu) - (1.0 + 1.0 / nu) * np.log(2.0))
        return base - 0.5 * np.log(s2) - 0.5 * np.abs(r / (np.sqrt(s2) * c)) ** nu
    raise ValueError(f"Unsupported dist_id: {dist_id}")


def filter_loglik_scalar(
    parameters: np.ndarray,
    resids: np.ndarray,
    k: int,
    p: int,
    o: int,
    q: int,
    backcast: float,
    var_bounds: np.ndarray,
    dist_id: int,
    dist_params: np.ndarray,
) -> float:
    size = 1 + p + o + q
    regimes = parameters[: k * size].reshape(k, size)
    free = parameters[k * size :].reshape(k, k - 1)
    variances = regime_variances(regimes, resids, p, o, q, backcast, var_bounds)
    log_dens = _compute_log_dens(resids, variances, dist_id, dist_params)
    trans = build_transition(free, k)
    initial = stationary_distribution(trans)
    loglik, _, _ = hamilton_filter(log_dens, trans, initial)
    return float(np.sum(loglik))


def filter_full(
    parameters: np.ndarray,
    resids: np.ndarray,
    k: int,
    p: int,
    o: int,
    q: int,
    backcast: float,
    var_bounds: np.ndarray,
    dist_id: int,
    dist_params: np.ndarray,
    compute_smooth: bool,
    compute_ll_vec: bool = True,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray | None, np.ndarray, np.ndarray, float]:
    size = 1 + p + o + q
    regimes = parameters[: k * size].reshape(k, size)
    free = parameters[k * size :].reshape(k, k - 1)
    variances = regime_variances(regimes, resids, p, o, q, backcast, var_bounds)
    log_dens = _compute_log_dens(resids, variances, dist_id, dist_params)
    trans = build_transition(free, k)
    initial = stationary_distribution(trans)
    loglik, predicted, filtered = hamilton_filter(log_dens, trans, initial)
    smoothed = kim_smoother(filtered, predicted, trans) if compute_smooth else None
    cvol = np.sqrt(np.sum(predicted * variances, axis=1))
    return loglik, predicted, filtered, smoothed, variances, trans, float(np.sum(loglik)), cvol


def order_regimes(parameters: np.ndarray, k: int, p: int, o: int, q: int) -> np.ndarray:
    parameters = to_array_1d(np.asarray(parameters, dtype=float))
    if k == 1:
        return parameters.copy()
    size = 1 + p + o + q
    regimes = parameters[: k * size].reshape(k, size)
    free = parameters[k * size :].reshape(k, k - 1)
    trans = np.empty((k, k))
    trans[:, :-1] = free
    trans[:, -1] = 1.0 - free.sum(1)
    omega = regimes[:, 0]
    pers = regimes[:, 1 : 1 + p].sum(1) + 0.5 * regimes[:, 1 + p : 1 + p + o].sum(1) + regimes[:, 1 + p + o :].sum(1)
    denom = 1.0 - pers
    with np.errstate(divide="ignore", invalid="ignore"):
        uncond = np.where(denom > 0, omega / np.where(denom > 0, denom, 1.0), np.inf)
    order = sorted(range(k), key=lambda j: (float(uncond[j]), float(omega[j])))
    if order == list(range(k)):
        return parameters.copy()
    new_trans = trans[np.ix_(order, order)]
    return to_array_1d(np.concatenate([regimes[order].ravel(), new_trans[:, :-1].ravel()]))


def filter_loglik_scalar_y(
    parameters: np.ndarray,
    y: np.ndarray,
    mu: float,
    k: int,
    p: int,
    o: int,
    q: int,
    backcast: float,
    var_bounds: np.ndarray,
    dist_id: int,
    dist_params: np.ndarray,
) -> float:
    return filter_loglik_scalar(parameters, y - mu, k, p, o, q, backcast, var_bounds, dist_id, dist_params)


def is_regimes_ordered(parameters: np.ndarray, k: int, p: int, o: int, q: int) -> bool:
    if k <= 1:
        return True
    return bool(np.array_equal(order_regimes(parameters, k, p, o, q), np.asarray(parameters, dtype=float)))


def backcast_and_var_bounds_demean(y: np.ndarray) -> tuple[float, np.ndarray]:
    if y.shape[0] == 0:
        return 0.0, np.empty((0, 2), dtype=float)
    return backcast_and_var_bounds(y - float(np.mean(y)))


def simulate_core(
    regimes: np.ndarray,
    trans: np.ndarray,
    initial_pi: np.ndarray,
    errors: np.ndarray,
    uniforms: np.ndarray,
    start_var: np.ndarray,
    p: int,
    o: int,
    q: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    total = errors.shape[0]
    k = regimes.shape[0]
    path = np.zeros(total, dtype=np.int64)
    if k > 1 and total > 0:
        initial = np.cumsum(initial_pi)
        cum = np.cumsum(trans, axis=1)
        state = min(int(np.searchsorted(initial, uniforms[0], side="right")), k - 1)
        path[0] = state
        for t in range(1, total):
            state = min(int(np.searchsorted(cum[state], uniforms[t], side="right")), k - 1)
            path[t] = state
    omega = regimes[:, 0]
    alpha = regimes[:, 1 : 1 + p]
    gamma = regimes[:, 1 + p : 1 + p + o]
    beta = regimes[:, 1 + p + o :]
    max_lag = max(p, o, q)
    sigma2 = np.zeros((total, k))
    data = np.zeros(total)
    sigma2[:max_lag] = start_var
    for t in range(min(max_lag, total)):
        data[t] = errors[t] * np.sqrt(sigma2[t, path[t]])
    for t in range(max_lag, total):
        value = omega.copy()
        for i in range(p):
            value += alpha[:, i] * data[t - 1 - i] ** 2
        for i in range(o):
            shock = data[t - 1 - i]
            value += gamma[:, i] * shock**2 * (shock < 0)
        for i in range(q):
            value += beta[:, i] * sigma2[t - 1 - i]
        sigma2[t] = value
        data[t] = errors[t] * np.sqrt(value[path[t]])
    selected = sigma2[np.arange(total), path]
    return data, selected, path
