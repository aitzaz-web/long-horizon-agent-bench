#!python
"""
Compiled kernels for the Markov-switching GARCH process.

The pure Python implementations in ``arch.univariate.volatility`` are used when
this module is not available. Every function here computes the same quantities
in the same order, so results agree to floating-point rounding.
"""

import numpy as np

cimport numpy as np
from libc.float cimport DBL_MIN
from libc.math cimport INFINITY, exp, fabs, isfinite, log, sqrt

np.import_array()

__all__ = [
    "hamilton_filter",
    "kim_smoother",
    "loglikelihood_gradient",
]

cdef double LOG_2PI = 1.8378770664093454835606594728112


cdef inline double _python_sum(const double* values, Py_ssize_t n) noexcept nogil:
    """
    sum() of a list of floats exactly as CPython 3.12 computes it: the first
    value, then Neumaier's compensated summation, with the compensation added
    at the end when it is non-zero and finite.
    """
    cdef double total, comp, x, t
    cdef Py_ssize_t i
    if n == 0:
        return 0.0
    total = values[0]
    comp = 0.0
    for i in range(1, n):
        x = values[i]
        t = total + x
        if fabs(total) >= fabs(x):
            comp += (total - t) + x
        else:
            comp += (x - t) + total
        total = t
    if comp != 0.0 and isfinite(comp):
        total += comp
    return total


def hamilton_filter(const double[:, ::1] dens,
                    const double[:, ::1] transition,
                    const double[::1] initial):
    """
    Recursion of the normalized Hamilton filter (see the pure Python loops in
    ``volatility._hamilton_filter``).

    ``dens`` holds the scaled densities exp(ln f - scale). The arithmetic is the
    same, operation by operation, as the Python loops (plain additions for two
    regimes, Python's compensated ``sum()`` for more), so the results are
    identical. The extension is compiled without floating-point contraction.

    Returns the normalizing constants and the predicted and filtered
    probabilities.
    """
    cdef Py_ssize_t nobs = dens.shape[0], k = dens.shape[1]
    cdef Py_ssize_t t, a, b
    cdef double c, p00, p01, p10, p11, a0, a1, j0, j1, f0, f1
    norm_arr = np.empty(nobs)
    pred_arr = np.empty((nobs, k))
    filt_arr = np.empty((nobs, k))
    cdef double[::1] norm = norm_arr
    cdef double[:, ::1] pred = pred_arr
    cdef double[:, ::1] filt = filt_arr
    cdef double[::1] prob = np.empty(k)
    cdef double[::1] joint = np.empty(k)
    cdef double[::1] terms = np.empty(k)
    if k == 2:
        p00 = transition[0, 0]
        p01 = transition[0, 1]
        p10 = transition[1, 0]
        p11 = transition[1, 1]
        a0 = initial[0]
        a1 = initial[1]
        for t in range(nobs):
            j0 = a0 * dens[t, 0]
            j1 = a1 * dens[t, 1]
            c = j0 + j1
            pred[t, 0] = a0
            pred[t, 1] = a1
            if c > 0.0:
                f0 = j0 / c
                f1 = j1 / c
            else:
                f0 = a0
                f1 = a1
                c = DBL_MIN
            filt[t, 0] = f0
            filt[t, 1] = f1
            norm[t] = c
            a0 = f0 * p00 + f1 * p10
            a1 = f0 * p01 + f1 * p11
        return norm_arr, pred_arr, filt_arr
    for a in range(k):
        prob[a] = initial[a]
    for t in range(nobs):
        for a in range(k):
            joint[a] = prob[a] * dens[t, a]
            pred[t, a] = prob[a]
        c = _python_sum(&joint[0], k)
        if c > 0.0:
            for a in range(k):
                filt[t, a] = joint[a] / c
        else:
            for a in range(k):
                filt[t, a] = prob[a]
            c = DBL_MIN
        norm[t] = c
        for b in range(k):
            for a in range(k):
                terms[a] = filt[t, a] * transition[a, b]
            prob[b] = _python_sum(&terms[0], k)
    return norm_arr, pred_arr, filt_arr


def kim_smoother(const double[:, ::1] filtered,
                 const double[:, ::1] predicted,
                 const double[:, ::1] transition):
    """Kim smoother (see ``volatility._kim_smoother``)."""
    cdef Py_ssize_t nobs = filtered.shape[0], k = filtered.shape[1]
    cdef Py_ssize_t t, a, b
    cdef double total, value
    smoothed_arr = np.empty((nobs, k))
    if nobs == 0:
        return smoothed_arr
    cdef double[:, ::1] smoothed = smoothed_arr
    cdef double[::1] ratio = np.empty(k)
    cdef double[::1] values = np.empty(k)
    for a in range(k):
        smoothed[nobs - 1, a] = filtered[nobs - 1, a]
    for t in range(nobs - 2, -1, -1):
        for b in range(k):
            if predicted[t + 1, b] > 0.0:
                ratio[b] = smoothed[t + 1, b] / predicted[t + 1, b]
            else:
                ratio[b] = 0.0
        total = 0.0
        for a in range(k):
            value = 0.0
            for b in range(k):
                value += transition[a, b] * ratio[b]
            values[a] = filtered[t, a] * value
            total += values[a]
        if total > 0.0:
            for a in range(k):
                smoothed[t, a] = values[a] / total
        else:
            for a in range(k):
                smoothed[t, a] = filtered[t, a]
    return smoothed_arr


def loglikelihood_gradient(const double[::1] resids,
                           const double[:, ::1] regressors,
                           const double[:, ::1] regimes,
                           const double[:, ::1] transition,
                           const double[::1] initial,
                           const double[:, ::1] initial_grad,
                           double backcast,
                           const double[:, ::1] var_bounds,
                           int p, int o, int q,
                           int dist,
                           const double[::1] dist_const):
    """
    Log-likelihood of a Markov-switching GARCH model and its gradient.

    Parameters are ordered as in ``ARCHModel``: the mean parameters (with
    residuals ``y - regressors @ mean``), the regime parameters, the free
    transition probabilities and the distribution parameters.

    ``dist`` is 0 (normal), 1 (Student's t) or 2 (skewed t). ``dist_const``
    holds the distribution constants and their derivatives, computed by the
    caller. ``initial_grad`` (k by number of free transition probabilities) is
    the derivative of the initial regime distribution.

    Returns
    -------
    llf : float
    grad : ndarray
    """
    cdef Py_ssize_t nobs = resids.shape[0], k = regimes.shape[0]
    cdef Py_ssize_t size = regimes.shape[1], nm = regressors.shape[1]
    cdef Py_ssize_t nfree = k * (k - 1)
    cdef Py_ssize_t nd = 0 if dist == 0 else (1 if dist == 1 else 2)
    cdef Py_ssize_t off_reg = nm, off_free = nm + k * size
    cdef Py_ssize_t off_dist = off_free + nfree
    cdef Py_ssize_t m = off_dist + nd
    cdef Py_ssize_t t, j, i, r, loc, lag, a, b, idx
    cdef double e, s, raw, factor, lower, upper, z, w, g, sgn, D, lw
    cdef double l_s, l_e, l_d0, l_d1, value, scale, c, dll, llf = 0.0
    cdef double nu, nu_c, cnu, half_nu1, u, eta, lam, a_c, b_c, c_c
    cdef double a_eta, a_lam, b_eta, b_lam, c_eta, lam_free
    cdef bint finite_all = True

    grad_arr = np.zeros(m)
    cdef double[::1] grad = grad_arr
    # residual transforms and their mean-parameter derivatives
    cdef double[::1] fres = np.empty(nobs)
    cdef double[::1] neg = np.empty(nobs)
    for t in range(nobs):
        e = resids[t]
        fres[t] = e * e
        neg[t] = 1.0 if e < 0 else 0.0
    # variances and their derivatives (own regime parameters and mean)
    cdef double[:, ::1] sig = np.empty((nobs, k))
    cdef double[:, :, ::1] dsig_own = np.zeros((nobs, k, size))
    cdef double[:, :, ::1] dsig_mean = np.zeros((nobs, k, nm if nm > 0 else 1))
    cdef double[::1] draw = np.empty(size)
    cdef double[::1] draw_m = np.empty(nm if nm > 0 else 1)
    for j in range(k):
        for t in range(nobs):
            for r in range(size):
                draw[r] = 0.0
            for i in range(nm):
                draw_m[i] = 0.0
            loc = 0
            raw = regimes[j, 0]
            draw[0] += 1.0
            loc = 1
            for i in range(p):
                lag = t - 1 - i
                if lag < 0:
                    raw += regimes[j, loc] * backcast
                    draw[loc] += backcast
                else:
                    raw += regimes[j, loc] * fres[lag]
                    draw[loc] += fres[lag]
                    for r in range(nm):
                        draw_m[r] += regimes[j, loc] * (-2.0 * resids[lag] * regressors[lag, r])
                loc += 1
            for i in range(o):
                lag = t - 1 - i
                if lag < 0:
                    raw += regimes[j, loc] * 0.5 * backcast
                    draw[loc] += 0.5 * backcast
                else:
                    raw += regimes[j, loc] * fres[lag] * neg[lag]
                    draw[loc] += fres[lag] * neg[lag]
                    if neg[lag] != 0.0:
                        for r in range(nm):
                            draw_m[r] += regimes[j, loc] * (-2.0 * resids[lag] * regressors[lag, r])
                loc += 1
            for i in range(q):
                lag = t - 1 - i
                if lag < 0:
                    raw += regimes[j, loc] * backcast
                    draw[loc] += backcast
                else:
                    raw += regimes[j, loc] * sig[lag, j]
                    draw[loc] += sig[lag, j]
                    for r in range(size):
                        draw[r] += regimes[j, loc] * dsig_own[lag, j, r]
                    for r in range(nm):
                        draw_m[r] += regimes[j, loc] * dsig_mean[lag, j, r]
                loc += 1
            lower = var_bounds[t, 0]
            upper = var_bounds[t, 1]
            if raw < lower:
                s = lower
                factor = 0.0
            elif raw > upper:
                if isfinite(raw):
                    s = upper + log(raw / upper)
                    factor = 1.0 / raw
                else:
                    s = upper + 1000
                    factor = 0.0
            else:
                s = raw
                factor = 1.0
            sig[t, j] = s
            for r in range(size):
                dsig_own[t, j, r] = factor * draw[r]
            for r in range(nm):
                dsig_mean[t, j, r] = factor * draw_m[r]

    # distribution constants
    if dist == 1:
        nu = dist_const[0]
        cnu = dist_const[1]      # log normalizing constant
        nu_c = dist_const[2]     # d cnu / d nu
        half_nu1 = (nu + 1.0) / 2.0
    elif dist == 2:
        eta = dist_const[0]
        lam = dist_const[1]      # lambda after clipping to (-1, 1)
        lam_free = dist_const[2]  # 1 if lambda was not clipped
        a_c = dist_const[3]
        b_c = dist_const[4]
        c_c = dist_const[5]
        a_eta = dist_const[6]
        a_lam = dist_const[7]
        b_eta = dist_const[8]
        b_lam = dist_const[9]
        c_eta = dist_const[10]
        half_nu1 = (eta + 1.0) / 2.0

    # filter state and its derivative
    cdef double[::1] prob = np.empty(k)
    cdef double[:, ::1] dprob = np.zeros((k, m))
    cdef double[::1] logd = np.empty(k)
    cdef double[::1] dens = np.empty(k)
    cdef double[:, ::1] dlogd = np.zeros((k, m))
    cdef double[::1] filt = np.empty(k)
    cdef double[:, ::1] dfilt = np.zeros((k, m))
    cdef double[:, ::1] num = np.zeros((k, m))
    cdef double[::1] dllt = np.zeros(m)
    for a in range(k):
        prob[a] = initial[a]
        for i in range(nfree):
            dprob[a, off_free + i] = initial_grad[a, i]

    cdef double[::1] dl_mean = np.empty(nm if nm > 0 else 1)
    cdef double[::1] l_sv = np.empty(k)
    cdef double[::1] l_d0v = np.empty(k)
    cdef double[::1] l_d1v = np.empty(k)
    cdef double pab, dj, wj
    for t in range(nobs):
        e = resids[t]
        # log densities and the derivatives with respect to the variance (l_sv),
        # the residual (l_e) and the distribution parameters (l_d0v, l_d1v)
        for j in range(k):
            s = sig[t, j]
            if dist == 0:
                logd[j] = -0.5 * (LOG_2PI + log(s) + e * e / s)
                l_s = -0.5 * (1.0 / s - e * e / (s * s))
                l_e = -e / s
            elif dist == 1:
                u = e * e / (s * (nu - 2.0))
                logd[j] = cnu - 0.5 * log(s) - half_nu1 * log(1.0 + u)
                l_s = -0.5 / s + half_nu1 * (u / s) / (1.0 + u)
                l_e = -half_nu1 * (2.0 * e / (s * (nu - 2.0))) / (1.0 + u)
                l_d0v[j] = nu_c - 0.5 * log(1.0 + u) + half_nu1 * (u / (nu - 2.0)) / (1.0 + u)
            else:
                z = e / sqrt(s)
                value = z + a_c / b_c
                sgn = 1.0 if value > 0 else (-1.0 if value < 0 else 0.0)
                D = 1.0 + sgn * lam
                w = (b_c * z + a_c) / D
                g = 1.0 + w * w / (eta - 2.0)
                logd[j] = log(b_c) + c_c - log(s) / 2.0 - half_nu1 * log(g)
                lw = -half_nu1 * (2.0 * w / (eta - 2.0)) / g
                l_e = lw * (b_c / D) / sqrt(s)
                l_s = -0.5 / s + lw * (b_c / D) * (-z / (2.0 * s))
                l_d0v[j] = (b_eta / b_c + c_eta - 0.5 * log(g)
                            + half_nu1 * (w * w / ((eta - 2.0) * (eta - 2.0))) / g
                            + lw * (a_eta / D + z * b_eta / D))
                l_d1v[j] = b_lam / b_c + lw * (a_lam / D + z * b_lam / D - lam_free * w * sgn / D)
            l_sv[j] = l_s
            # derivative with respect to the mean parameters
            for r in range(nm):
                dlogd[j, r] = l_s * dsig_mean[t, j, r] - l_e * regressors[t, r]
        # scaled densities
        scale = logd[0]
        for j in range(1, k):
            if logd[j] > scale:
                scale = logd[j]
        if not isfinite(scale):
            finite_all = False
            scale = 0.0
        c = 0.0
        for j in range(k):
            value = exp(logd[j] - scale)
            dens[j] = value if isfinite(value) else 0.0
            c += prob[j] * dens[j]
        if k == 1:
            llf += logd[0]
            for r in range(nm):
                grad[r] += dlogd[0, r]
            for r in range(size):
                grad[off_reg + r] += l_sv[0] * dsig_own[t, 0, r]
            if dist > 0:
                grad[off_dist] += l_d0v[0]
            if dist == 2:
                grad[off_dist + 1] += l_d1v[0]
            continue
        if c > 0.0:
            llf += log(c) + scale
            # num[j] = dens_j * (dprob_j + prob_j * dlogd_j); dlogd_j is sparse
            for i in range(m):
                dllt[i] = 0.0
            for j in range(k):
                dj = dens[j]
                wj = dj * prob[j]
                for i in range(m):
                    num[j, i] = dj * dprob[j, i]
                for r in range(nm):
                    num[j, r] += wj * dlogd[j, r]
                idx = off_reg + j * size
                for r in range(size):
                    num[j, idx + r] += wj * l_sv[j] * dsig_own[t, j, r]
                if dist > 0:
                    num[j, off_dist] += wj * l_d0v[j]
                if dist == 2:
                    num[j, off_dist + 1] += wj * l_d1v[j]
                for i in range(m):
                    dllt[i] += num[j, i]
            for i in range(m):
                dllt[i] /= c
                grad[i] += dllt[i]
            for j in range(k):
                filt[j] = prob[j] * dens[j] / c
                for i in range(m):
                    dfilt[j, i] = num[j, i] / c - filt[j] * dllt[i]
        else:
            llf += log(DBL_MIN) + scale
            for j in range(k):
                filt[j] = prob[j]
                for i in range(m):
                    dfilt[j, i] = dprob[j, i]
        # predicted probabilities for t + 1
        for b in range(k):
            value = 0.0
            for i in range(m):
                dprob[b, i] = 0.0
            for a in range(k):
                pab = transition[a, b]
                value += filt[a] * pab
                for i in range(m):
                    dprob[b, i] += pab * dfilt[a, i]
            prob[b] = value
        for a in range(k):
            for b in range(k - 1):
                idx = off_free + a * (k - 1) + b
                dprob[b, idx] += filt[a]
                dprob[k - 1, idx] -= filt[a]
    if not finite_all:
        return -INFINITY, np.full(m, np.nan)
    return llf, grad_arr

