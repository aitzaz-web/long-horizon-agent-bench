# cython: language_level=3, boundscheck=False, wraparound=False, cdivision=True, initializedcheck=False

import numpy as np
cimport numpy as np
from libc.float cimport DBL_MAX, DBL_MIN
from libc.math cimport INFINITY, NAN, exp, fabs, isfinite, isnan, lgamma, log, log1p, pow, sqrt
from libc.stdlib cimport free, malloc

from arch.univariate._msgarch_python import _lstsq_stationary

np.import_array()

DIST_CUSTOM = -1
DIST_NORMAL = 0
DIST_STUDENTST = 1
DIST_SKEWSTUDENT = 2
DIST_GED = 3

cdef double M_PI_VAL = 3.141592653589793238462643383279502884
cdef double LOG_2PI = 1.837877066409345483560659472811235279
cdef double LOG_2 = 0.693147180559945309417232121458176568

ctypedef struct DistPrecomp:
    int dist_id
    double c0
    double half_dfp1
    double dfm2
    double inv_dfm2
    double const_a
    double const_b
    double a_over_b
    double lam_eff
    double inv_kap_pos
    double inv_kap_neg
    double ged_nu
    double ged_c
    bint valid_fast


cdef inline double clamp_var(double s2, double lb, double ub) noexcept nogil:
    if s2 < lb:
        return lb
    elif s2 > ub:
        if s2 > DBL_MAX:
            return ub + 1000.0
        else:
            return ub + log(s2 / ub)
    return s2


cdef inline void init_dist_precomp(DistPrecomp* d, int dist_id, const double* dp) noexcept nogil:
    cdef double nu, eta, lam, const_c, const_a, const_b, log_c, b_sq
    d.dist_id = dist_id
    d.c0 = 0.0
    d.half_dfp1 = 0.0
    d.dfm2 = 1.0
    d.inv_dfm2 = 1.0
    d.const_a = 0.0
    d.const_b = 1.0
    d.a_over_b = 0.0
    d.lam_eff = 0.0
    d.inv_kap_pos = 1.0
    d.inv_kap_neg = 1.0
    d.ged_nu = 2.0
    d.ged_c = 1.0
    d.valid_fast = False
    if dist_id == 0:
        d.c0 = -0.5 * LOG_2PI
        d.valid_fast = True
    elif dist_id == 1:
        nu = dp[0]
        d.dfm2 = nu - 2.0
        d.half_dfp1 = 0.5 * (nu + 1.0)
        if isfinite(nu) and d.dfm2 > 0.0:
            d.inv_dfm2 = 1.0 / d.dfm2
            d.c0 = lgamma(d.half_dfp1) - lgamma(0.5 * nu) - 0.5 * log(M_PI_VAL * d.dfm2)
            d.valid_fast = isfinite(d.c0)
        else:
            d.c0 = -INFINITY if d.dfm2 == 0.0 else NAN
    elif dist_id == 2:
        eta = dp[0]
        lam = dp[1]
        d.dfm2 = eta - 2.0
        d.half_dfp1 = 0.5 * (eta + 1.0)
        if isfinite(eta) and d.dfm2 > 0.0:
            d.inv_dfm2 = 1.0 / d.dfm2
            const_c = lgamma(d.half_dfp1) - lgamma(0.5 * eta) - 0.5 * log(M_PI_VAL * d.dfm2)
        else:
            const_c = -INFINITY if d.dfm2 == 0.0 else NAN
        const_a = 4.0 * lam * exp(const_c) * d.dfm2 / (eta - 1.0)
        b_sq = 1.0 + 3.0 * lam * lam - const_a * const_a
        const_b = sqrt(b_sq) if b_sq >= 0.0 else NAN
        d.const_a = const_a
        d.const_b = const_b
        d.a_over_b = const_a / const_b
        if fabs(lam) >= 1.0:
            if lam > 0.0:
                d.lam_eff = 1.0 - 1e-6
            elif lam < 0.0:
                d.lam_eff = -(1.0 - 1e-6)
            else:
                d.lam_eff = 0.0
        else:
            d.lam_eff = lam
        d.inv_kap_pos = 1.0 / (1.0 + d.lam_eff)
        d.inv_kap_neg = 1.0 / (1.0 - d.lam_eff)
        d.c0 = log(const_b) + const_c
        d.valid_fast = isfinite(d.c0) and isfinite(d.a_over_b) and d.dfm2 > 0.0
    elif dist_id == 3:
        nu = dp[0]
        d.ged_nu = nu
        log_c = 0.5 * (-2.0 / nu * LOG_2 + lgamma(1.0 / nu) - lgamma(3.0 / nu))
        d.ged_c = exp(log_c)
        d.c0 = log(nu) - log_c - lgamma(1.0 / nu) - (1.0 + 1.0 / nu) * LOG_2


cdef inline double eval_log_dens(const DistPrecomp* d, double r, double e2, double s2) noexcept nogil:
    cdef double z, w, sgn, tv, u
    if d.dist_id == 0:
        return -0.5 * (LOG_2PI + log(s2) + e2 / s2)
    elif d.dist_id == 1:
        return d.c0 - 0.5 * log(s2) - d.half_dfp1 * log(1.0 + e2 / (s2 * d.dfm2))
    elif d.dist_id == 2:
        z = r / sqrt(s2)
        w = z + d.a_over_b
        if w > 0.0:
            sgn = 1.0
        elif w < 0.0:
            sgn = -1.0
        elif w == 0.0:
            sgn = 0.0
        else:
            sgn = NAN
        tv = (d.const_b * z + d.const_a) / (1.0 + sgn * d.lam_eff)
        u = tv * tv
        return d.c0 - 0.5 * log(s2) - d.half_dfp1 * log(1.0 + u / d.dfm2)
    else:
        return d.c0 - 0.5 * log(s2) - 0.5 * pow(fabs(r / (sqrt(s2) * d.ged_c)), d.ged_nu)


cdef inline double eval_q_fast(const DistPrecomp* d, double r, double e2, double s2, double inv_sig) noexcept nogil:
    cdef double z, w, inv_kap, tv, u
    if d.dist_id == 0:
        return -0.5 * e2 * (inv_sig * inv_sig)
    elif d.dist_id == 1:
        return -d.half_dfp1 * log1p(e2 * (inv_sig * inv_sig) * d.inv_dfm2)
    else:
        z = r * inv_sig
        w = z + d.a_over_b
        if w > 0.0:
            inv_kap = d.inv_kap_pos
        elif w < 0.0:
            inv_kap = d.inv_kap_neg
        else:
            inv_kap = 1.0
        tv = (d.const_b * z + d.const_a) * inv_kap
        u = tv * tv
        return -d.half_dfp1 * log1p(u * d.inv_dfm2)


cdef inline void fill_transition(const double* free_ptr, int k, double* trans) noexcept nogil:
    cdef int a, b
    cdef double row_sum, v, last
    if k == 1:
        trans[0] = 1.0
        return
    for a in range(k):
        row_sum = 0.0
        for b in range(k - 1):
            v = free_ptr[a * (k - 1) + b]
            if v < 0.0:
                v = 0.0
            elif v > 1.0:
                v = 1.0
            trans[a * k + b] = v
            row_sum += v
        last = 1.0 - row_sum
        if last < 0.0:
            last = 0.0
        trans[a * k + (k - 1)] = last
        row_sum += last
        if row_sum != 1.0:
            for b in range(k):
                trans[a * k + b] /= row_sum


def order_regimes(const double[::1] parameters, int k, int p, int o, int q):
    cdef int size = 1 + p + o + q
    cdef int n_tot = parameters.shape[0]
    cdef const double* ptr = &parameters[0]
    cdef np.ndarray[np.float64_t, ndim=1] out
    cdef double* out_ptr
    cdef double uncond_stack[32]
    cdef double omega_stack[32]
    cdef int ord_stack[32]
    cdef double* uncond = uncond_stack
    cdef double* omegas = omega_stack
    cdef int* order = ord_stack
    cdef int j, i, a, b, oj, oa, ob, tmp_i
    cdef double pers, denom, om, u_prev, o_prev, row_s
    cdef bint already_sorted = True

    if k == 1:
        return np.asarray(parameters, dtype=np.float64).copy()

    if k > 32:
        uncond = <double*>malloc(2 * k * sizeof(double))
        omegas = uncond + k
        order = <int*>malloc(k * sizeof(int))

    try:
        for j in range(k):
            om = ptr[j * size]
            omegas[j] = om
            pers = 0.0
            for i in range(1, 1 + p):
                pers += ptr[j * size + i]
            for i in range(1 + p, 1 + p + o):
                pers += 0.5 * ptr[j * size + i]
            for i in range(1 + p + o, size):
                pers += ptr[j * size + i]
            denom = 1.0 - pers
            uncond[j] = (om / denom) if denom > 0.0 else INFINITY
            order[j] = j
            if j > 0:
                u_prev = uncond[j - 1]
                o_prev = omegas[j - 1]
                if (uncond[j] < u_prev) or (uncond[j] == u_prev and om < o_prev):
                    already_sorted = False

        if already_sorted:
            return np.asarray(parameters, dtype=np.float64).copy()

        for j in range(1, k):
            tmp_i = order[j]
            i = j - 1
            while i >= 0:
                oj = order[i]
                if (uncond[tmp_i] < uncond[oj]) or (
                    uncond[tmp_i] == uncond[oj] and omegas[tmp_i] < omegas[oj]
                ):
                    order[i + 1] = oj
                    i -= 1
                else:
                    break
            order[i + 1] = tmp_i

        out = np.empty(n_tot, dtype=np.float64)
        out_ptr = <double*>out.data
        for j in range(k):
            oj = order[j]
            for i in range(size):
                out_ptr[j * size + i] = ptr[oj * size + i]
        for a in range(k):
            oa = order[a]
            row_s = 0.0
            for b in range(k - 1):
                row_s += ptr[k * size + oa * (k - 1) + b]
            for b in range(k - 1):
                ob = order[b]
                if ob < k - 1:
                    out_ptr[k * size + a * (k - 1) + b] = ptr[k * size + oa * (k - 1) + ob]
                else:
                    out_ptr[k * size + a * (k - 1) + b] = 1.0 - row_s
        return out
    finally:
        if k > 32:
            free(uncond)
            free(order)


cdef int _stationary_fast(const double* trans, int k, double* pi) noexcept nogil:
    cdef double s, a00, a01, a10, a11, b0, b1, det, p0, p1, p2, tot, acc
    cdef int i, j, col, piv, m
    cdef double max_val, tmp, factor
    cdef double mat[16 * 17]
    if k == 1:
        pi[0] = 1.0
        return 1
    if k == 2:
        s = trans[1] + trans[2]
        if isfinite(s) and s > 1e-12:
            p0 = trans[2] / s
            p1 = trans[1] / s
            if p0 < 0.0:
                p0 = 0.0
            if p1 < 0.0:
                p1 = 0.0
            tot = p0 + p1
            if isfinite(tot) and tot > 0.0:
                pi[0] = p0 / tot
                pi[1] = p1 / tot
                return 1
        return 0
    if k == 3:
        a00 = 1.0 - trans[0] + trans[6]
        a01 = trans[6] - trans[3]
        b0 = trans[6]
        a10 = trans[7] - trans[1]
        a11 = 1.0 - trans[4] + trans[7]
        b1 = trans[7]
        det = a00 * a11 - a01 * a10
        if isfinite(det) and fabs(det) > 1e-12:
            p0 = (b0 * a11 - b1 * a01) / det
            p1 = (a00 * b1 - a10 * b0) / det
            p2 = 1.0 - p0 - p1
            if p0 < 0.0:
                p0 = 0.0
            if p1 < 0.0:
                p1 = 0.0
            if p2 < 0.0:
                p2 = 0.0
            tot = p0 + p1 + p2
            if isfinite(tot) and tot > 0.0:
                pi[0] = p0 / tot
                pi[1] = p1 / tot
                pi[2] = p2 / tot
                for j in range(3):
                    acc = pi[0] * trans[j] + pi[1] * trans[3 + j] + pi[2] * trans[6 + j] - pi[j]
                    if not isfinite(acc) or fabs(acc) > 1e-12:
                        return 0
                return 1
        return 0
    if k <= 16:
        m = k - 1
        for i in range(m):
            for j in range(m):
                mat[i * (m + 1) + j] = (1.0 if i == j else 0.0) - trans[j * k + i] + trans[m * k + i]
            mat[i * (m + 1) + m] = trans[m * k + i]
        for col in range(m):
            piv = col
            max_val = fabs(mat[col * (m + 1) + col])
            for i in range(col + 1, m):
                if fabs(mat[i * (m + 1) + col]) > max_val:
                    max_val = fabs(mat[i * (m + 1) + col])
                    piv = i
            if not isfinite(max_val) or max_val <= 1e-11:
                return 0
            if piv != col:
                for j in range(col, m + 1):
                    tmp = mat[col * (m + 1) + j]
                    mat[col * (m + 1) + j] = mat[piv * (m + 1) + j]
                    mat[piv * (m + 1) + j] = tmp
            for i in range(col + 1, m):
                factor = mat[i * (m + 1) + col] / mat[col * (m + 1) + col]
                for j in range(col, m + 1):
                    mat[i * (m + 1) + j] -= factor * mat[col * (m + 1) + j]
        tot = 0.0
        for i in range(m - 1, -1, -1):
            acc = mat[i * (m + 1) + m]
            for j in range(i + 1, m):
                acc -= mat[i * (m + 1) + j] * pi[j]
            pi[i] = acc / mat[i * (m + 1) + i]
            tot += pi[i]
        pi[m] = 1.0 - tot
        tot = 0.0
        for i in range(k):
            if pi[i] < 0.0:
                pi[i] = 0.0
            tot += pi[i]
        if not isfinite(tot) or tot <= 0.0:
            return 0
        for i in range(k):
            pi[i] /= tot
        for j in range(k):
            acc = -pi[j]
            for i in range(k):
                acc += pi[i] * trans[i * k + j]
            if not isfinite(acc) or fabs(acc) > 1e-12:
                return 0
        return 1
    return 0


def stationary_distribution(const double[:, ::1] transition):
    cdef int k = <int>transition.shape[0]
    cdef np.ndarray[np.float64_t, ndim=1] out = np.empty(k, dtype=np.float64)
    cdef double* out_ptr = <double*>out.data
    if _stationary_fast(&transition[0, 0], k, out_ptr):
        return out
    return _lstsq_stationary(np.asarray(transition))


def build_transition(const double[:, ::1] free, int k):
    cdef np.ndarray[np.float64_t, ndim=2] out = np.empty((k, k), dtype=np.float64)
    if k == 1:
        out[0, 0] = 1.0
        return out
    fill_transition(&free[0, 0], k, <double*>out.data)
    return out


def is_regimes_ordered(const double[::1] parameters, int k, int p, int o, int q):
    cdef int size = 1 + p + o + q
    cdef const double* ptr = &parameters[0]
    cdef int j, i
    cdef double om, pers, denom, unc, u_prev = -INFINITY, o_prev = -INFINITY
    if k <= 1:
        return True
    for j in range(k):
        om = ptr[j * size]
        pers = 0.0
        for i in range(1, 1 + p):
            pers += ptr[j * size + i]
        for i in range(1 + p, 1 + p + o):
            pers += 0.5 * ptr[j * size + i]
        for i in range(1 + p + o, size):
            pers += ptr[j * size + i]
        denom = 1.0 - pers
        unc = (om / denom) if denom > 0.0 else INFINITY
        if j > 0 and ((unc < u_prev) or (unc == u_prev and om < o_prev)):
            return False
        u_prev = unc
        o_prev = om
    return True


def backcast_and_var_bounds_demean(const double[::1] y):
    cdef Py_ssize_t nobs = y.shape[0]
    cdef Py_ssize_t tau = 75 if nobs >= 75 else nobs
    cdef Py_ssize_t t
    cdef double w_t = 1.0, sum_w = 0.0, bc = 0.0
    cdef double r, r2, sum_y = 0.0, sum_dr2 = 0.0, mean_y, var_r, max_r2 = 0.0
    cdef double min_ub, lb_floor, ub_ceil, vb, lo, hi, prev_r2
    cdef double w_buf[75]
    cdef np.ndarray[np.float64_t, ndim=2] out = np.empty((nobs, 2), dtype=np.float64)
    cdef double* out_ptr = <double*>out.data

    if nobs == 0:
        return 0.0, out

    for t in range(nobs):
        sum_y += y[t]
    mean_y = sum_y / <double>nobs

    for t in range(tau):
        w_buf[t] = w_t
        sum_w += w_t
        w_t *= 0.94
    for t in range(tau):
        r = y[t] - mean_y
        bc += (r * r) * (w_buf[t] / sum_w)

    for t in range(nobs):
        r = y[t] - mean_y
        r2 = r * r
        sum_dr2 += r2
        if t == 0 or r2 > max_r2 or isnan(r2):
            max_r2 = r2
    var_r = sum_dr2 / <double>nobs

    min_ub = 1.0 + max_r2
    lb_floor = var_r / 1e8
    ub_ceil = 1e7 * min_ub

    vb = bc
    vb = clamp_var(vb, -1.0, 1.7e308)
    lo = vb * 1e-6
    if lo < lb_floor: lo = lb_floor
    hi = vb * 1e6
    if hi < min_ub: hi = min_ub
    if hi > ub_ceil: hi = ub_ceil
    out_ptr[0] = lo
    out_ptr[1] = hi

    for t in range(1, nobs):
        r = y[t - 1] - mean_y
        prev_r2 = r * r
        vb = 0.06 * prev_r2 + 0.94 * vb
        vb = clamp_var(vb, -1.0, 1.7e308)
        lo = vb * 1e-6
        if lo < lb_floor: lo = lb_floor
        hi = vb * 1e6
        if hi < min_ub: hi = min_ub
        if hi > ub_ceil: hi = ub_ceil
        out_ptr[2 * t] = lo
        out_ptr[2 * t + 1] = hi

    return bc, out


def backcast_and_var_bounds(const double[::1] resids):
    cdef Py_ssize_t nobs = resids.shape[0]
    cdef Py_ssize_t tau = 75 if nobs >= 75 else nobs
    cdef Py_ssize_t t
    cdef double w_t = 1.0, sum_w = 0.0, bc = 0.0
    cdef double r, r2, sum_r = 0.0, sum_dr2 = 0.0, mean_r, var_r, max_r2 = 0.0
    cdef double min_ub, lb_floor, ub_ceil, vb, lo, hi, prev_r2
    cdef double w_buf[75]
    cdef np.ndarray[np.float64_t, ndim=2] out = np.empty((nobs, 2), dtype=np.float64)
    cdef double* out_ptr = <double*>out.data

    if nobs == 0:
        return 0.0, out

    for t in range(tau):
        w_buf[t] = w_t
        sum_w += w_t
        w_t *= 0.94
    for t in range(tau):
        r = resids[t]
        bc += (r * r) * (w_buf[t] / sum_w)

    for t in range(nobs):
        r = resids[t]
        sum_r += r
        r2 = r * r
        if t == 0 or r2 > max_r2 or isnan(r2):
            max_r2 = r2
    mean_r = sum_r / <double>nobs
    for t in range(nobs):
        r = resids[t] - mean_r
        sum_dr2 += r * r
    var_r = sum_dr2 / <double>nobs

    min_ub = 1.0 + max_r2
    lb_floor = var_r / 1e8
    ub_ceil = 1e7 * min_ub

    vb = 0.06 * bc + 0.94 * bc
    vb = clamp_var(vb, -1.0, 1.7e308)
    lo = vb * 1e-6
    if lo < lb_floor:
        lo = lb_floor
    hi = vb * 1e6
    if hi < min_ub:
        hi = min_ub
    if hi > ub_ceil:
        hi = ub_ceil
    out_ptr[0] = lo
    out_ptr[1] = hi

    for t in range(1, nobs):
        r = resids[t - 1]
        prev_r2 = r * r
        vb = 0.06 * prev_r2 + 0.94 * vb
        vb = clamp_var(vb, -1.0, 1.7e308)
        lo = vb * 1e-6
        if lo < lb_floor:
            lo = lb_floor
        hi = vb * 1e6
        if hi < min_ub:
            hi = min_ub
        if hi > ub_ceil:
            hi = ub_ceil
        out_ptr[2 * t] = lo
        out_ptr[2 * t + 1] = hi

    return bc, out


def regime_variances(
    const double[:, ::1] regimes,
    const double[::1] resids,
    int p,
    int o,
    int q,
    double backcast,
    const double[:, ::1] var_bounds,
):
    cdef Py_ssize_t nobs = resids.shape[0]
    cdef int k = <int>regimes.shape[0]
    cdef int rsize = 1 + p + o + q
    cdef np.ndarray[np.float64_t, ndim=2] out = np.empty((nobs, k), dtype=np.float64)
    cdef double* out_ptr = <double*>out.data
    cdef const double* reg_ptr = &regimes[0, 0]
    cdef const double* vb_ptr = &var_bounds[0, 0] if nobs > 0 else NULL
    cdef Py_ssize_t t
    cdef int j, i, loc
    cdef double lb, ub, val, r_lag, e2_prev, s0, s1, s2
    cdef double om0, al0, be0, om1, al1, be1, om2, al2, be2

    if nobs == 0:
        return out

    if p == 1 and o == 0 and q == 1:
        if k == 2:
            om0 = reg_ptr[0]; al0 = reg_ptr[1]; be0 = reg_ptr[2]
            om1 = reg_ptr[3]; al1 = reg_ptr[4]; be1 = reg_ptr[5]
            s0 = backcast; s1 = backcast; e2_prev = backcast
            for t in range(nobs):
                lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
                s0 = clamp_var(om0 + al0 * e2_prev + be0 * s0, lb, ub)
                s1 = clamp_var(om1 + al1 * e2_prev + be1 * s1, lb, ub)
                out_ptr[2 * t] = s0
                out_ptr[2 * t + 1] = s1
                r_lag = resids[t]
                e2_prev = r_lag * r_lag
            return out
        elif k == 3:
            om0 = reg_ptr[0]; al0 = reg_ptr[1]; be0 = reg_ptr[2]
            om1 = reg_ptr[3]; al1 = reg_ptr[4]; be1 = reg_ptr[5]
            om2 = reg_ptr[6]; al2 = reg_ptr[7]; be2 = reg_ptr[8]
            s0 = backcast; s1 = backcast; s2 = backcast; e2_prev = backcast
            for t in range(nobs):
                lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
                s0 = clamp_var(om0 + al0 * e2_prev + be0 * s0, lb, ub)
                s1 = clamp_var(om1 + al1 * e2_prev + be1 * s1, lb, ub)
                s2 = clamp_var(om2 + al2 * e2_prev + be2 * s2, lb, ub)
                out_ptr[3 * t] = s0
                out_ptr[3 * t + 1] = s1
                out_ptr[3 * t + 2] = s2
                r_lag = resids[t]
                e2_prev = r_lag * r_lag
            return out

    for t in range(nobs):
        lb = vb_ptr[2 * t]
        ub = vb_ptr[2 * t + 1]
        for j in range(k):
            loc = j * rsize
            val = reg_ptr[loc]
            loc += 1
            for i in range(p):
                if t - 1 - i < 0:
                    val += reg_ptr[loc] * backcast
                else:
                    r_lag = resids[t - 1 - i]
                    val += reg_ptr[loc] * (r_lag * r_lag)
                loc += 1
            for i in range(o):
                if t - 1 - i < 0:
                    val += reg_ptr[loc] * 0.5 * backcast
                else:
                    r_lag = resids[t - 1 - i]
                    if r_lag < 0.0:
                        val += reg_ptr[loc] * (r_lag * r_lag)
                loc += 1
            for i in range(q):
                if t - 1 - i < 0:
                    val += reg_ptr[loc] * backcast
                else:
                    val += reg_ptr[loc] * out_ptr[(t - 1 - i) * k + j]
                loc += 1
            out_ptr[t * k + j] = clamp_var(val, lb, ub)
    return out


cdef inline void _hamilton_step_general(
    const double* ld,
    const double* trans,
    double* prob,
    double* pred_row,
    double* filt_row,
    double* ll_out,
    int k,
    double* joint_buf,
) noexcept nogil:
    cdef int j, a, b
    cdef double scale = ld[0], v, d_j, c = 0.0, acc
    cdef bint is_fin
    for j in range(1, k):
        v = ld[j]
        if isnan(v):
            scale = NAN
            break
        elif v > scale:
            scale = v
    is_fin = isfinite(scale)
    if not is_fin:
        scale = 0.0
    for j in range(k):
        if pred_row != NULL:
            pred_row[j] = prob[j]
        if is_fin and ld[j] == scale:
            d_j = 1.0
        else:
            d_j = exp(ld[j] - scale)
            if not isfinite(d_j):
                d_j = 0.0
        v = prob[j] * d_j
        joint_buf[j] = v
        c += v
    if c > 0.0:
        for j in range(k):
            joint_buf[j] /= c
    else:
        for j in range(k):
            joint_buf[j] = prob[j]
        c = DBL_MIN
    if filt_row != NULL:
        for j in range(k):
            filt_row[j] = joint_buf[j]
    ll_out[0] = (log(c) + scale) if is_fin else -INFINITY
    for b in range(k):
        acc = 0.0
        for a in range(k):
            acc += joint_buf[a] * trans[a * k + b]
        prob[b] = acc


def hamilton_filter(
    const double[:, ::1] log_densities,
    const double[:, ::1] transition,
    const double[::1] initial,
):
    cdef Py_ssize_t nobs = log_densities.shape[0]
    cdef int k = <int>log_densities.shape[1]
    cdef np.ndarray[np.float64_t, ndim=1] loglik = np.empty(nobs, dtype=np.float64)
    cdef np.ndarray[np.float64_t, ndim=2] predicted = np.empty((nobs, k), dtype=np.float64)
    cdef np.ndarray[np.float64_t, ndim=2] filtered = np.empty((nobs, k), dtype=np.float64)
    cdef double* ll_ptr = <double*>loglik.data
    cdef double* pred_ptr = <double*>predicted.data
    cdef double* filt_ptr = <double*>filtered.data
    cdef const double* ld_ptr = &log_densities[0, 0] if nobs > 0 else NULL
    cdef const double* tr_ptr = &transition[0, 0]
    cdef Py_ssize_t t
    cdef int j
    cdef double a0, a1, p00, p01, p10, p11, ld0, ld1, sc, d0, d1, j0, j1, c, f0, f1
    cdef bint is_fin
    cdef double prob_stack[32]
    cdef double joint_stack[32]
    cdef double* prob_buf = prob_stack
    cdef double* joint_buf = joint_stack

    if nobs == 0:
        return loglik, predicted, filtered

    if k == 1:
        for t in range(nobs):
            pred_ptr[t] = 1.0
            filt_ptr[t] = 1.0
            ld0 = ld_ptr[t]
            ll_ptr[t] = ld0 if isfinite(ld0) else -INFINITY
        return loglik, predicted, filtered

    if k == 2:
        p00 = tr_ptr[0]; p01 = tr_ptr[1]
        p10 = tr_ptr[2]; p11 = tr_ptr[3]
        a0 = initial[0]; a1 = initial[1]
        for t in range(nobs):
            ld0 = ld_ptr[2 * t]; ld1 = ld_ptr[2 * t + 1]
            if isnan(ld0) or isnan(ld1):
                sc = NAN
            else:
                sc = ld0 if ld0 >= ld1 else ld1
            is_fin = isfinite(sc)
            if not is_fin:
                sc = 0.0
                d0 = exp(ld0)
                if not isfinite(d0): d0 = 0.0
                d1 = exp(ld1)
                if not isfinite(d1): d1 = 0.0
            else:
                d0 = 1.0 if ld0 == sc else exp(ld0 - sc)
                d1 = 1.0 if ld1 == sc else exp(ld1 - sc)
            j0 = a0 * d0
            j1 = a1 * d1
            c = j0 + j1
            pred_ptr[2 * t] = a0
            pred_ptr[2 * t + 1] = a1
            if c > 0.0:
                f0 = j0 / c
                f1 = j1 / c
            else:
                f0 = a0
                f1 = a1
                c = DBL_MIN
            filt_ptr[2 * t] = f0
            filt_ptr[2 * t + 1] = f1
            ll_ptr[t] = (log(c) + sc) if is_fin else -INFINITY
            a0 = f0 * p00 + f1 * p10
            a1 = f0 * p01 + f1 * p11
        return loglik, predicted, filtered

    if k > 32:
        prob_buf = <double*>malloc(2 * k * sizeof(double))
        joint_buf = prob_buf + k
    try:
        for j in range(k):
            prob_buf[j] = initial[j]
        for t in range(nobs):
            _hamilton_step_general(
                &ld_ptr[t * k],
                tr_ptr,
                prob_buf,
                &pred_ptr[t * k],
                &filt_ptr[t * k],
                &ll_ptr[t],
                k,
                joint_buf,
            )
    finally:
        if k > 32:
            free(prob_buf)
    return loglik, predicted, filtered


cdef void _kim_smoother_core(
    const double* filt_ptr,
    const double* pred_ptr,
    const double* tr_ptr,
    double* sm_ptr,
    Py_ssize_t nobs,
    int k,
) noexcept nogil:
    cdef Py_ssize_t t
    cdef int a, b
    cdef double r0, r1, r2, v0, v1, v2, tot, nxt_b, acc
    cdef double p00, p01, p02, p10, p11, p12, p20, p21, p22
    cdef double ratio_stack[32]
    cdef double* ratio_buf = ratio_stack

    if nobs == 0:
        return
    for a in range(k):
        sm_ptr[(nobs - 1) * k + a] = filt_ptr[(nobs - 1) * k + a]
    if nobs == 1:
        return

    if k == 1:
        for t in range(nobs - 2, -1, -1):
            sm_ptr[t] = filt_ptr[t]
        return

    if k == 2:
        p00 = tr_ptr[0]; p01 = tr_ptr[1]
        p10 = tr_ptr[2]; p11 = tr_ptr[3]
        for t in range(nobs - 2, -1, -1):
            nxt_b = pred_ptr[2 * (t + 1)]
            r0 = sm_ptr[2 * (t + 1)] / nxt_b if nxt_b > 0.0 else 0.0
            nxt_b = pred_ptr[2 * (t + 1) + 1]
            r1 = sm_ptr[2 * (t + 1) + 1] / nxt_b if nxt_b > 0.0 else 0.0
            v0 = filt_ptr[2 * t] * (p00 * r0 + p01 * r1)
            v1 = filt_ptr[2 * t + 1] * (p10 * r0 + p11 * r1)
            tot = v0 + v1
            if tot > 0.0:
                sm_ptr[2 * t] = v0 / tot
                sm_ptr[2 * t + 1] = v1 / tot
            else:
                sm_ptr[2 * t] = filt_ptr[2 * t]
                sm_ptr[2 * t + 1] = filt_ptr[2 * t + 1]
        return

    if k == 3:
        p00 = tr_ptr[0]; p01 = tr_ptr[1]; p02 = tr_ptr[2]
        p10 = tr_ptr[3]; p11 = tr_ptr[4]; p12 = tr_ptr[5]
        p20 = tr_ptr[6]; p21 = tr_ptr[7]; p22 = tr_ptr[8]
        for t in range(nobs - 2, -1, -1):
            nxt_b = pred_ptr[3 * (t + 1)]
            r0 = sm_ptr[3 * (t + 1)] / nxt_b if nxt_b > 0.0 else 0.0
            nxt_b = pred_ptr[3 * (t + 1) + 1]
            r1 = sm_ptr[3 * (t + 1) + 1] / nxt_b if nxt_b > 0.0 else 0.0
            nxt_b = pred_ptr[3 * (t + 1) + 2]
            r2 = sm_ptr[3 * (t + 1) + 2] / nxt_b if nxt_b > 0.0 else 0.0
            v0 = filt_ptr[3 * t] * (p00 * r0 + p01 * r1 + p02 * r2)
            v1 = filt_ptr[3 * t + 1] * (p10 * r0 + p11 * r1 + p12 * r2)
            v2 = filt_ptr[3 * t + 2] * (p20 * r0 + p21 * r1 + p22 * r2)
            tot = v0 + v1 + v2
            if tot > 0.0:
                sm_ptr[3 * t] = v0 / tot
                sm_ptr[3 * t + 1] = v1 / tot
                sm_ptr[3 * t + 2] = v2 / tot
            else:
                sm_ptr[3 * t] = filt_ptr[3 * t]
                sm_ptr[3 * t + 1] = filt_ptr[3 * t + 1]
                sm_ptr[3 * t + 2] = filt_ptr[3 * t + 2]
        return

    if k > 32:
        ratio_buf = <double*>malloc(k * sizeof(double))
    for t in range(nobs - 2, -1, -1):
        for b in range(k):
            nxt_b = pred_ptr[(t + 1) * k + b]
            ratio_buf[b] = sm_ptr[(t + 1) * k + b] / nxt_b if nxt_b > 0.0 else 0.0
        tot = 0.0
        for a in range(k):
            acc = 0.0
            for b in range(k):
                acc += tr_ptr[a * k + b] * ratio_buf[b]
            acc *= filt_ptr[t * k + a]
            sm_ptr[t * k + a] = acc
            tot += acc
        if tot > 0.0:
            for a in range(k):
                sm_ptr[t * k + a] /= tot
        else:
            for a in range(k):
                sm_ptr[t * k + a] = filt_ptr[t * k + a]
    if k > 32:
        free(ratio_buf)


def kim_smoother(
    const double[:, ::1] filtered,
    const double[:, ::1] predicted,
    const double[:, ::1] transition,
):
    cdef Py_ssize_t nobs = filtered.shape[0]
    cdef int k = <int>filtered.shape[1]
    cdef np.ndarray[np.float64_t, ndim=2] smoothed = np.empty((nobs, k), dtype=np.float64)
    if nobs == 0:
        return smoothed
    _kim_smoother_core(
        &filtered[0, 0],
        &predicted[0, 0],
        &transition[0, 0],
        <double*>smoothed.data,
        nobs,
        k,
    )
    return smoothed



cdef int _fast_scalar_g11(
    const double* p_ptr,
    const double* y_ptr,
    double mu,
    Py_ssize_t nobs,
    int k,
    double backcast,
    const double* vb_ptr,
    const DistPrecomp* dc,
    const double* trans_ptr,
    const double* init_prob,
    double* total_ll_out,
) noexcept nogil:
    cdef int dist_id = dc.dist_id
    cdef Py_ssize_t t
    cdef double om0, al0, be0, om1, al1, be1, om2, al2, be2
    cdef double p00, p01, p02, p10, p11, p12, p20, p21, p22
    cdef double a0, a1, a2, s0, s1, s2, e2_prev, lb, ub, r, e2
    cdef double isig0, isig1, isig2, q0, q1, q2, sc, d0, d1, d2, j0, j1, j2, c, inv_c, f0, f1, f2
    cdef double z, w, inv_kap, tv
    cdef double sum_sc = 0.0, prod_c = 1.0, log_prod = 0.0
    cdef double hdf = dc.half_dfp1, inv_dfm = dc.inv_dfm2, cb = dc.const_b, ca = dc.const_a, aob = dc.a_over_b, ikp = dc.inv_kap_pos, ikn = dc.inv_kap_neg

    if not dc.valid_fast or (dist_id != 0 and dist_id != 2):
        return 0

    if k == 2:
        om0 = p_ptr[0]; al0 = p_ptr[1]; be0 = p_ptr[2]
        om1 = p_ptr[3]; al1 = p_ptr[4]; be1 = p_ptr[5]
        p00 = trans_ptr[0]; p01 = trans_ptr[1]
        p10 = trans_ptr[2]; p11 = trans_ptr[3]
        a0 = init_prob[0]; a1 = init_prob[1]
        s0 = backcast; s1 = backcast; e2_prev = backcast
        if dist_id == 0:
            for t in range(nobs):
                lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
                s0 = clamp_var(om0 + al0 * e2_prev + be0 * s0, lb, ub)
                s1 = clamp_var(om1 + al1 * e2_prev + be1 * s1, lb, ub)
                r = y_ptr[t] - mu; e2 = r * r
                if not (1e-30 < s0 < 1e30 and 1e-30 < s1 < 1e30 and isfinite(e2)): return 0
                isig0 = 1.0 / sqrt(s0); isig1 = 1.0 / sqrt(s1)
                q0 = -0.5 * e2 * (isig0 * isig0)
                q1 = -0.5 * e2 * (isig1 * isig1)
                if q0 >= q1:
                    sc = q0; d0 = isig0; d1 = isig1 * exp(q1 - q0)
                else:
                    sc = q1; d0 = isig0 * exp(q0 - q1); d1 = isig1
                j0 = a0 * d0; j1 = a1 * d1; c = j0 + j1
                if not (c > 0.0): return 0
                inv_c = 1.0 / c; f0 = j0 * inv_c; f1 = j1 * inv_c
                sum_sc += sc
                prod_c *= c
                if not (1e-80 < prod_c < 1e80):
                    log_prod += log(prod_c); prod_c = 1.0
                a0 = f0 * p00 + f1 * p10; a1 = f0 * p01 + f1 * p11
                e2_prev = e2
        else:
            for t in range(nobs):
                lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
                s0 = clamp_var(om0 + al0 * e2_prev + be0 * s0, lb, ub)
                s1 = clamp_var(om1 + al1 * e2_prev + be1 * s1, lb, ub)
                r = y_ptr[t] - mu; e2 = r * r
                if not (1e-30 < s0 < 1e30 and 1e-30 < s1 < 1e30 and isfinite(e2)): return 0
                isig0 = 1.0 / sqrt(s0); isig1 = 1.0 / sqrt(s1)
                z = r * isig0; w = z + aob
                inv_kap = ikp if w > 0.0 else (ikn if w < 0.0 else 1.0)
                tv = (cb * z + ca) * inv_kap; q0 = -hdf * log1p((tv * tv) * inv_dfm)
                z = r * isig1; w = z + aob
                inv_kap = ikp if w > 0.0 else (ikn if w < 0.0 else 1.0)
                tv = (cb * z + ca) * inv_kap; q1 = -hdf * log1p((tv * tv) * inv_dfm)
                if not (isfinite(q0) and isfinite(q1)): return 0
                if q0 >= q1:
                    sc = q0; d0 = isig0; d1 = isig1 * exp(q1 - q0)
                else:
                    sc = q1; d0 = isig0 * exp(q0 - q1); d1 = isig1
                j0 = a0 * d0; j1 = a1 * d1; c = j0 + j1
                if not (c > 0.0): return 0
                inv_c = 1.0 / c; f0 = j0 * inv_c; f1 = j1 * inv_c
                sum_sc += sc
                prod_c *= c
                if not (1e-80 < prod_c < 1e80):
                    log_prod += log(prod_c); prod_c = 1.0
                a0 = f0 * p00 + f1 * p10; a1 = f0 * p01 + f1 * p11
                e2_prev = e2
        total_ll_out[0] = log_prod + log(prod_c) + sum_sc + <double>nobs * dc.c0
        return 1

    if k == 3:
        om0 = p_ptr[0]; al0 = p_ptr[1]; be0 = p_ptr[2]
        om1 = p_ptr[3]; al1 = p_ptr[4]; be1 = p_ptr[5]
        om2 = p_ptr[6]; al2 = p_ptr[7]; be2 = p_ptr[8]
        p00 = trans_ptr[0]; p01 = trans_ptr[1]; p02 = trans_ptr[2]
        p10 = trans_ptr[3]; p11 = trans_ptr[4]; p12 = trans_ptr[5]
        p20 = trans_ptr[6]; p21 = trans_ptr[7]; p22 = trans_ptr[8]
        a0 = init_prob[0]; a1 = init_prob[1]; a2 = init_prob[2]
        s0 = backcast; s1 = backcast; s2 = backcast; e2_prev = backcast
        if dist_id == 0:
            for t in range(nobs):
                lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
                s0 = clamp_var(om0 + al0 * e2_prev + be0 * s0, lb, ub)
                s1 = clamp_var(om1 + al1 * e2_prev + be1 * s1, lb, ub)
                s2 = clamp_var(om2 + al2 * e2_prev + be2 * s2, lb, ub)
                r = y_ptr[t] - mu; e2 = r * r
                if not (1e-30 < s0 < 1e30 and 1e-30 < s1 < 1e30 and 1e-30 < s2 < 1e30 and isfinite(e2)): return 0
                isig0 = 1.0 / sqrt(s0); isig1 = 1.0 / sqrt(s1); isig2 = 1.0 / sqrt(s2)
                q0 = -0.5 * e2 * (isig0 * isig0)
                q1 = -0.5 * e2 * (isig1 * isig1)
                q2 = -0.5 * e2 * (isig2 * isig2)
                sc = q0
                if q1 > sc: sc = q1
                if q2 > sc: sc = q2
                d0 = isig0 if q0 == sc else isig0 * exp(q0 - sc)
                d1 = isig1 if q1 == sc else isig1 * exp(q1 - sc)
                d2 = isig2 if q2 == sc else isig2 * exp(q2 - sc)
                j0 = a0 * d0; j1 = a1 * d1; j2 = a2 * d2; c = j0 + j1 + j2
                if not (c > 0.0): return 0
                inv_c = 1.0 / c; f0 = j0 * inv_c; f1 = j1 * inv_c; f2 = j2 * inv_c
                sum_sc += sc
                prod_c *= c
                if not (1e-80 < prod_c < 1e80):
                    log_prod += log(prod_c); prod_c = 1.0
                a0 = f0 * p00 + f1 * p10 + f2 * p20
                a1 = f0 * p01 + f1 * p11 + f2 * p21
                a2 = f0 * p02 + f1 * p12 + f2 * p22
                e2_prev = e2
        else:
            for t in range(nobs):
                lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
                s0 = clamp_var(om0 + al0 * e2_prev + be0 * s0, lb, ub)
                s1 = clamp_var(om1 + al1 * e2_prev + be1 * s1, lb, ub)
                s2 = clamp_var(om2 + al2 * e2_prev + be2 * s2, lb, ub)
                r = y_ptr[t] - mu; e2 = r * r
                if not (1e-30 < s0 < 1e30 and 1e-30 < s1 < 1e30 and 1e-30 < s2 < 1e30 and isfinite(e2)): return 0
                isig0 = 1.0 / sqrt(s0); isig1 = 1.0 / sqrt(s1); isig2 = 1.0 / sqrt(s2)
                z = r * isig0; w = z + aob
                inv_kap = ikp if w > 0.0 else (ikn if w < 0.0 else 1.0)
                tv = (cb * z + ca) * inv_kap; q0 = -hdf * log1p((tv * tv) * inv_dfm)
                z = r * isig1; w = z + aob
                inv_kap = ikp if w > 0.0 else (ikn if w < 0.0 else 1.0)
                tv = (cb * z + ca) * inv_kap; q1 = -hdf * log1p((tv * tv) * inv_dfm)
                z = r * isig2; w = z + aob
                inv_kap = ikp if w > 0.0 else (ikn if w < 0.0 else 1.0)
                tv = (cb * z + ca) * inv_kap; q2 = -hdf * log1p((tv * tv) * inv_dfm)
                if not (isfinite(q0) and isfinite(q1) and isfinite(q2)): return 0
                sc = q0
                if q1 > sc: sc = q1
                if q2 > sc: sc = q2
                d0 = isig0 if q0 == sc else isig0 * exp(q0 - sc)
                d1 = isig1 if q1 == sc else isig1 * exp(q1 - sc)
                d2 = isig2 if q2 == sc else isig2 * exp(q2 - sc)
                j0 = a0 * d0; j1 = a1 * d1; j2 = a2 * d2; c = j0 + j1 + j2
                if not (c > 0.0): return 0
                inv_c = 1.0 / c; f0 = j0 * inv_c; f1 = j1 * inv_c; f2 = j2 * inv_c
                sum_sc += sc
                prod_c *= c
                if not (1e-80 < prod_c < 1e80):
                    log_prod += log(prod_c); prod_c = 1.0
                a0 = f0 * p00 + f1 * p10 + f2 * p20
                a1 = f0 * p01 + f1 * p11 + f2 * p21
                a2 = f0 * p02 + f1 * p12 + f2 * p22
                e2_prev = e2
        total_ll_out[0] = log_prod + log(prod_c) + sum_sc + <double>nobs * dc.c0
        return 1
    return 0


cdef int _fast_full_nollvec_g11(
    const double* p_ptr,
    const double* r_ptr,
    Py_ssize_t nobs,
    int k,
    double backcast,
    const double* vb_ptr,
    const DistPrecomp* dc,
    const double* trans_ptr,
    const double* init_prob,
    double* var_ptr,
    double* pred_ptr,
    double* filt_ptr,
    double* cv_ptr,
    double* total_ll_out,
) noexcept nogil:
    cdef int dist_id = dc.dist_id
    cdef Py_ssize_t t
    cdef double om0, al0, be0, om1, al1, be1, om2, al2, be2
    cdef double p00, p01, p02, p10, p11, p12, p20, p21, p22
    cdef double a0, a1, a2, s0, s1, s2, e2_prev, lb, ub, r, e2
    cdef double isig0, isig1, isig2, q0, q1, q2, sc, d0, d1, d2, j0, j1, j2, c, inv_c, f0, f1, f2
    cdef double z, w, inv_kap, tv
    cdef double sum_sc = 0.0, prod_c = 1.0, log_prod = 0.0
    cdef double hdf = dc.half_dfp1, inv_dfm = dc.inv_dfm2, cb = dc.const_b, ca = dc.const_a, aob = dc.a_over_b, ikp = dc.inv_kap_pos, ikn = dc.inv_kap_neg

    if not dc.valid_fast or (dist_id != 0 and dist_id != 2):
        return 0

    if k == 2:
        om0 = p_ptr[0]; al0 = p_ptr[1]; be0 = p_ptr[2]
        om1 = p_ptr[3]; al1 = p_ptr[4]; be1 = p_ptr[5]
        p00 = trans_ptr[0]; p01 = trans_ptr[1]; p10 = trans_ptr[2]; p11 = trans_ptr[3]
        a0 = init_prob[0]; a1 = init_prob[1]
        s0 = backcast; s1 = backcast; e2_prev = backcast
        if dist_id == 0:
            for t in range(nobs):
                lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
                s0 = clamp_var(om0 + al0 * e2_prev + be0 * s0, lb, ub)
                s1 = clamp_var(om1 + al1 * e2_prev + be1 * s1, lb, ub)
                r = r_ptr[t]; e2 = r * r
                if not (1e-30 < s0 < 1e30 and 1e-30 < s1 < 1e30 and isfinite(e2)): return 0
                var_ptr[2 * t] = s0; var_ptr[2 * t + 1] = s1
                pred_ptr[2 * t] = a0; pred_ptr[2 * t + 1] = a1
                cv_ptr[t] = sqrt(a0 * s0 + a1 * s1)
                isig0 = 1.0 / sqrt(s0); isig1 = 1.0 / sqrt(s1)
                q0 = -0.5 * e2 * (isig0 * isig0); q1 = -0.5 * e2 * (isig1 * isig1)
                if q0 >= q1: sc = q0; d0 = isig0; d1 = isig1 * exp(q1 - q0)
                else: sc = q1; d0 = isig0 * exp(q0 - q1); d1 = isig1
                j0 = a0 * d0; j1 = a1 * d1; c = j0 + j1
                if not (c > 0.0): return 0
                inv_c = 1.0 / c; f0 = j0 * inv_c; f1 = j1 * inv_c
                filt_ptr[2 * t] = f0; filt_ptr[2 * t + 1] = f1
                sum_sc += sc; prod_c *= c
                if not (1e-80 < prod_c < 1e80): log_prod += log(prod_c); prod_c = 1.0
                a0 = f0 * p00 + f1 * p10; a1 = f0 * p01 + f1 * p11
                e2_prev = e2
        else:
            for t in range(nobs):
                lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
                s0 = clamp_var(om0 + al0 * e2_prev + be0 * s0, lb, ub)
                s1 = clamp_var(om1 + al1 * e2_prev + be1 * s1, lb, ub)
                r = r_ptr[t]; e2 = r * r
                if not (1e-30 < s0 < 1e30 and 1e-30 < s1 < 1e30 and isfinite(e2)): return 0
                var_ptr[2 * t] = s0; var_ptr[2 * t + 1] = s1
                pred_ptr[2 * t] = a0; pred_ptr[2 * t + 1] = a1
                cv_ptr[t] = sqrt(a0 * s0 + a1 * s1)
                isig0 = 1.0 / sqrt(s0); isig1 = 1.0 / sqrt(s1)
                z = r * isig0; w = z + aob
                inv_kap = ikp if w > 0.0 else (ikn if w < 0.0 else 1.0)
                tv = (cb * z + ca) * inv_kap; q0 = -hdf * log1p((tv * tv) * inv_dfm)
                z = r * isig1; w = z + aob
                inv_kap = ikp if w > 0.0 else (ikn if w < 0.0 else 1.0)
                tv = (cb * z + ca) * inv_kap; q1 = -hdf * log1p((tv * tv) * inv_dfm)
                if not (isfinite(q0) and isfinite(q1)): return 0
                if q0 >= q1: sc = q0; d0 = isig0; d1 = isig1 * exp(q1 - q0)
                else: sc = q1; d0 = isig0 * exp(q0 - q1); d1 = isig1
                j0 = a0 * d0; j1 = a1 * d1; c = j0 + j1
                if not (c > 0.0): return 0
                inv_c = 1.0 / c; f0 = j0 * inv_c; f1 = j1 * inv_c
                filt_ptr[2 * t] = f0; filt_ptr[2 * t + 1] = f1
                sum_sc += sc; prod_c *= c
                if not (1e-80 < prod_c < 1e80): log_prod += log(prod_c); prod_c = 1.0
                a0 = f0 * p00 + f1 * p10; a1 = f0 * p01 + f1 * p11
                e2_prev = e2
        total_ll_out[0] = log_prod + log(prod_c) + sum_sc + <double>nobs * dc.c0
        return 1

    if k == 3:
        om0 = p_ptr[0]; al0 = p_ptr[1]; be0 = p_ptr[2]
        om1 = p_ptr[3]; al1 = p_ptr[4]; be1 = p_ptr[5]
        om2 = p_ptr[6]; al2 = p_ptr[7]; be2 = p_ptr[8]
        p00 = trans_ptr[0]; p01 = trans_ptr[1]; p02 = trans_ptr[2]
        p10 = trans_ptr[3]; p11 = trans_ptr[4]; p12 = trans_ptr[5]
        p20 = trans_ptr[6]; p21 = trans_ptr[7]; p22 = trans_ptr[8]
        a0 = init_prob[0]; a1 = init_prob[1]; a2 = init_prob[2]
        s0 = backcast; s1 = backcast; s2 = backcast; e2_prev = backcast
        if dist_id == 0:
            for t in range(nobs):
                lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
                s0 = clamp_var(om0 + al0 * e2_prev + be0 * s0, lb, ub)
                s1 = clamp_var(om1 + al1 * e2_prev + be1 * s1, lb, ub)
                s2 = clamp_var(om2 + al2 * e2_prev + be2 * s2, lb, ub)
                r = r_ptr[t]; e2 = r * r
                if not (1e-30 < s0 < 1e30 and 1e-30 < s1 < 1e30 and 1e-30 < s2 < 1e30 and isfinite(e2)): return 0
                var_ptr[3 * t] = s0; var_ptr[3 * t + 1] = s1; var_ptr[3 * t + 2] = s2
                pred_ptr[3 * t] = a0; pred_ptr[3 * t + 1] = a1; pred_ptr[3 * t + 2] = a2
                cv_ptr[t] = sqrt(a0 * s0 + a1 * s1 + a2 * s2)
                isig0 = 1.0 / sqrt(s0); isig1 = 1.0 / sqrt(s1); isig2 = 1.0 / sqrt(s2)
                q0 = -0.5 * e2 * (isig0 * isig0); q1 = -0.5 * e2 * (isig1 * isig1); q2 = -0.5 * e2 * (isig2 * isig2)
                sc = q0
                if q1 > sc: sc = q1
                if q2 > sc: sc = q2
                d0 = isig0 if q0 == sc else isig0 * exp(q0 - sc)
                d1 = isig1 if q1 == sc else isig1 * exp(q1 - sc)
                d2 = isig2 if q2 == sc else isig2 * exp(q2 - sc)
                j0 = a0 * d0; j1 = a1 * d1; j2 = a2 * d2; c = j0 + j1 + j2
                if not (c > 0.0): return 0
                inv_c = 1.0 / c; f0 = j0 * inv_c; f1 = j1 * inv_c; f2 = j2 * inv_c
                filt_ptr[3 * t] = f0; filt_ptr[3 * t + 1] = f1; filt_ptr[3 * t + 2] = f2
                sum_sc += sc; prod_c *= c
                if not (1e-80 < prod_c < 1e80): log_prod += log(prod_c); prod_c = 1.0
                a0 = f0 * p00 + f1 * p10 + f2 * p20
                a1 = f0 * p01 + f1 * p11 + f2 * p21
                a2 = f0 * p02 + f1 * p12 + f2 * p22
                e2_prev = e2
        else:
            for t in range(nobs):
                lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
                s0 = clamp_var(om0 + al0 * e2_prev + be0 * s0, lb, ub)
                s1 = clamp_var(om1 + al1 * e2_prev + be1 * s1, lb, ub)
                s2 = clamp_var(om2 + al2 * e2_prev + be2 * s2, lb, ub)
                r = r_ptr[t]; e2 = r * r
                if not (1e-30 < s0 < 1e30 and 1e-30 < s1 < 1e30 and 1e-30 < s2 < 1e30 and isfinite(e2)): return 0
                var_ptr[3 * t] = s0; var_ptr[3 * t + 1] = s1; var_ptr[3 * t + 2] = s2
                pred_ptr[3 * t] = a0; pred_ptr[3 * t + 1] = a1; pred_ptr[3 * t + 2] = a2
                cv_ptr[t] = sqrt(a0 * s0 + a1 * s1 + a2 * s2)
                isig0 = 1.0 / sqrt(s0); isig1 = 1.0 / sqrt(s1); isig2 = 1.0 / sqrt(s2)
                z = r * isig0; w = z + aob
                inv_kap = ikp if w > 0.0 else (ikn if w < 0.0 else 1.0)
                tv = (cb * z + ca) * inv_kap; q0 = -hdf * log1p((tv * tv) * inv_dfm)
                z = r * isig1; w = z + aob
                inv_kap = ikp if w > 0.0 else (ikn if w < 0.0 else 1.0)
                tv = (cb * z + ca) * inv_kap; q1 = -hdf * log1p((tv * tv) * inv_dfm)
                z = r * isig2; w = z + aob
                inv_kap = ikp if w > 0.0 else (ikn if w < 0.0 else 1.0)
                tv = (cb * z + ca) * inv_kap; q2 = -hdf * log1p((tv * tv) * inv_dfm)
                if not (isfinite(q0) and isfinite(q1) and isfinite(q2)): return 0
                sc = q0
                if q1 > sc: sc = q1
                if q2 > sc: sc = q2
                d0 = isig0 if q0 == sc else isig0 * exp(q0 - sc)
                d1 = isig1 if q1 == sc else isig1 * exp(q1 - sc)
                d2 = isig2 if q2 == sc else isig2 * exp(q2 - sc)
                j0 = a0 * d0; j1 = a1 * d1; j2 = a2 * d2; c = j0 + j1 + j2
                if not (c > 0.0): return 0
                inv_c = 1.0 / c; f0 = j0 * inv_c; f1 = j1 * inv_c; f2 = j2 * inv_c
                filt_ptr[3 * t] = f0; filt_ptr[3 * t + 1] = f1; filt_ptr[3 * t + 2] = f2
                sum_sc += sc; prod_c *= c
                if not (1e-80 < prod_c < 1e80): log_prod += log(prod_c); prod_c = 1.0
                a0 = f0 * p00 + f1 * p10 + f2 * p20
                a1 = f0 * p01 + f1 * p11 + f2 * p21
                a2 = f0 * p02 + f1 * p12 + f2 * p22
                e2_prev = e2
        total_ll_out[0] = log_prod + log(prod_c) + sum_sc + <double>nobs * dc.c0
        return 1
    return 0


def filter_loglik_scalar_y(
    const double[::1] parameters,
    const double[::1] y,
    double mu,
    int k,
    int p,
    int o,
    int q,
    double backcast,
    const double[:, ::1] var_bounds,
    int dist_id,
    const double[::1] dist_params,
):
    cdef Py_ssize_t nobs = y.shape[0]
    cdef int rsize = 1 + p + o + q
    cdef const double* p_ptr = &parameters[0]
    cdef const double* y_ptr = &y[0] if nobs > 0 else NULL
    cdef const double* vb_ptr = &var_bounds[0, 0] if nobs > 0 else NULL
    cdef DistPrecomp dc
    cdef double trans_stack[16 * 16]
    cdef double prob_stack[16]
    cdef double joint_stack[16]
    cdef double ld_stack[16]
    cdef double* trans_ptr = trans_stack
    cdef double* prob_ptr = prob_stack
    cdef double* joint_ptr = joint_stack
    cdef double* ld_ptr = ld_stack
    cdef np.ndarray[np.float64_t, ndim=2] trans_arr
    cdef np.ndarray[np.float64_t, ndim=1] init_arr
    cdef double* var_hist = NULL
    cdef int hist_len, h_idx, lag_idx
    cdef Py_ssize_t t
    cdef int j, i, loc
    cdef double total_ll = 0.0, sum_sc = 0.0, prod_c = 1.0, log_prod = 0.0, ll_t = 0.0
    cdef double lb, ub, r, e2, e2_prev, val, r_lag
    cdef double s0, s1, s2, isig0, isig1, isig2, a0, a1, a2, q0, q1, q2, sc, d0, d1, d2, j0, j1, j2, c, f0, f1, f2
    cdef double om0, al0, be0, om1, al1, be1, om2, al2, be2
    cdef double p00, p01, p02, p10, p11, p12, p20, p21, p22
    cdef bint is_fin, use_fast_q

    if nobs == 0:
        return 0.0

    init_dist_precomp(&dc, dist_id, &dist_params[0] if dist_params.shape[0] > 0 else NULL)
    use_fast_q = dc.valid_fast and (dist_id == 0 or dist_id == 1 or dist_id == 2)

    if k <= 16:
        fill_transition(&p_ptr[k * rsize], k, trans_ptr)
        if not _stationary_fast(trans_ptr, k, prob_ptr):
            trans_arr = np.empty((k, k), dtype=np.float64)
            for j in range(k * k):
                (<double*>trans_arr.data)[j] = trans_ptr[j]
            init_arr = _lstsq_stationary(trans_arr)
            for j in range(k):
                prob_ptr[j] = init_arr[j]
    else:
        trans_arr = np.empty((k, k), dtype=np.float64)
        trans_ptr = <double*>trans_arr.data
        fill_transition(&p_ptr[k * rsize], k, trans_ptr)
        init_arr = _lstsq_stationary(trans_arr)
        prob_ptr = <double*>malloc(3 * k * sizeof(double))
        joint_ptr = prob_ptr + k
        ld_ptr = prob_ptr + 2 * k
        for j in range(k):
            prob_ptr[j] = init_arr[j]

    if p == 1 and o == 0 and q == 1 and (k == 2 or k == 3) and _fast_scalar_g11(p_ptr, y_ptr, mu, nobs, k, backcast, vb_ptr, &dc, trans_ptr, prob_ptr, &total_ll):
        return total_ll
    if p == 1 and o == 0 and q == 1:
        if k == 2:
            om0 = p_ptr[0]; al0 = p_ptr[1]; be0 = p_ptr[2]
            om1 = p_ptr[3]; al1 = p_ptr[4]; be1 = p_ptr[5]
            p00 = trans_ptr[0]; p01 = trans_ptr[1]
            p10 = trans_ptr[2]; p11 = trans_ptr[3]
            a0 = prob_ptr[0]; a1 = prob_ptr[1]
            s0 = backcast; s1 = backcast; e2_prev = backcast
            for t in range(nobs):
                lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
                s0 = clamp_var(om0 + al0 * e2_prev + be0 * s0, lb, ub)
                s1 = clamp_var(om1 + al1 * e2_prev + be1 * s1, lb, ub)
                r = y_ptr[t] - mu
                e2 = r * r
                if use_fast_q and 1e-30 < s0 < 1e30 and 1e-30 < s1 < 1e30 and isfinite(e2):
                    isig0 = 1.0 / sqrt(s0)
                    isig1 = 1.0 / sqrt(s1)
                    q0 = eval_q_fast(&dc, r, e2, s0, isig0)
                    q1 = eval_q_fast(&dc, r, e2, s1, isig1)
                    if isfinite(q0) and isfinite(q1):
                        if q0 >= q1:
                            sc = q0; d0 = isig0; d1 = isig1 * exp(q1 - q0)
                        else:
                            sc = q1; d0 = isig0 * exp(q0 - q1); d1 = isig1
                        j0 = a0 * d0; j1 = a1 * d1; c = j0 + j1
                        if c > 0.0:
                            f0 = j0 / c; f1 = j1 / c
                        else:
                            f0 = a0; f1 = a1; c = DBL_MIN
                        total_ll += log(c) + sc + dc.c0
                        a0 = f0 * p00 + f1 * p10
                        a1 = f0 * p01 + f1 * p11
                        e2_prev = e2
                        continue
                q0 = eval_log_dens(&dc, r, e2, s0)
                q1 = eval_log_dens(&dc, r, e2, s1)
                sc = NAN if (isnan(q0) or isnan(q1)) else (q0 if q0 >= q1 else q1)
                is_fin = isfinite(sc)
                if not is_fin: sc = 0.0
                d0 = exp(q0 - sc)
                if not isfinite(d0): d0 = 0.0
                d1 = exp(q1 - sc)
                if not isfinite(d1): d1 = 0.0
                j0 = a0 * d0; j1 = a1 * d1; c = j0 + j1
                if c > 0.0:
                    f0 = j0 / c; f1 = j1 / c
                else:
                    f0 = a0; f1 = a1; c = DBL_MIN
                total_ll += (log(c) + sc) if is_fin else -INFINITY
                a0 = f0 * p00 + f1 * p10
                a1 = f0 * p01 + f1 * p11
                e2_prev = e2
            return total_ll
        elif k == 3:
            om0 = p_ptr[0]; al0 = p_ptr[1]; be0 = p_ptr[2]
            om1 = p_ptr[3]; al1 = p_ptr[4]; be1 = p_ptr[5]
            om2 = p_ptr[6]; al2 = p_ptr[7]; be2 = p_ptr[8]
            p00 = trans_ptr[0]; p01 = trans_ptr[1]; p02 = trans_ptr[2]
            p10 = trans_ptr[3]; p11 = trans_ptr[4]; p12 = trans_ptr[5]
            p20 = trans_ptr[6]; p21 = trans_ptr[7]; p22 = trans_ptr[8]
            a0 = prob_ptr[0]; a1 = prob_ptr[1]; a2 = prob_ptr[2]
            s0 = backcast; s1 = backcast; s2 = backcast; e2_prev = backcast
            for t in range(nobs):
                lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
                s0 = clamp_var(om0 + al0 * e2_prev + be0 * s0, lb, ub)
                s1 = clamp_var(om1 + al1 * e2_prev + be1 * s1, lb, ub)
                s2 = clamp_var(om2 + al2 * e2_prev + be2 * s2, lb, ub)
                r = y_ptr[t] - mu
                e2 = r * r
                if use_fast_q and 1e-30 < s0 < 1e30 and 1e-30 < s1 < 1e30 and 1e-30 < s2 < 1e30 and isfinite(e2):
                    isig0 = 1.0 / sqrt(s0); isig1 = 1.0 / sqrt(s1); isig2 = 1.0 / sqrt(s2)
                    q0 = eval_q_fast(&dc, r, e2, s0, isig0)
                    q1 = eval_q_fast(&dc, r, e2, s1, isig1)
                    q2 = eval_q_fast(&dc, r, e2, s2, isig2)
                    if isfinite(q0) and isfinite(q1) and isfinite(q2):
                        sc = q0
                        if q1 > sc: sc = q1
                        if q2 > sc: sc = q2
                        d0 = isig0 if q0 == sc else isig0 * exp(q0 - sc)
                        d1 = isig1 if q1 == sc else isig1 * exp(q1 - sc)
                        d2 = isig2 if q2 == sc else isig2 * exp(q2 - sc)
                        j0 = a0 * d0; j1 = a1 * d1; j2 = a2 * d2
                        c = j0 + j1 + j2
                        if c > 0.0:
                            f0 = j0 / c; f1 = j1 / c; f2 = j2 / c
                        else:
                            f0 = a0; f1 = a1; f2 = a2; c = DBL_MIN
                        total_ll += log(c) + sc + dc.c0
                        a0 = f0 * p00 + f1 * p10 + f2 * p20
                        a1 = f0 * p01 + f1 * p11 + f2 * p21
                        a2 = f0 * p02 + f1 * p12 + f2 * p22
                        e2_prev = e2
                        continue
                q0 = eval_log_dens(&dc, r, e2, s0)
                q1 = eval_log_dens(&dc, r, e2, s1)
                q2 = eval_log_dens(&dc, r, e2, s2)
                if isnan(q0) or isnan(q1) or isnan(q2):
                    sc = NAN
                else:
                    sc = q0
                    if q1 > sc: sc = q1
                    if q2 > sc: sc = q2
                is_fin = isfinite(sc)
                if not is_fin: sc = 0.0
                d0 = exp(q0 - sc)
                if not isfinite(d0): d0 = 0.0
                d1 = exp(q1 - sc)
                if not isfinite(d1): d1 = 0.0
                d2 = exp(q2 - sc)
                if not isfinite(d2): d2 = 0.0
                j0 = a0 * d0; j1 = a1 * d1; j2 = a2 * d2
                c = j0 + j1 + j2
                if c > 0.0:
                    f0 = j0 / c; f1 = j1 / c; f2 = j2 / c
                else:
                    f0 = a0; f1 = a1; f2 = a2; c = DBL_MIN
                total_ll += (log(c) + sc) if is_fin else -INFINITY
                a0 = f0 * p00 + f1 * p10 + f2 * p20
                a1 = f0 * p01 + f1 * p11 + f2 * p21
                a2 = f0 * p02 + f1 * p12 + f2 * p22
                e2_prev = e2
            return total_ll

    hist_len = q + 1 if q > 0 else 1
    var_hist = <double*>malloc(hist_len * k * sizeof(double))
    try:
        for t in range(nobs):
            lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
            h_idx = <int>(t % hist_len)
            r = y_ptr[t] - mu; e2 = r * r
            for j in range(k):
                loc = j * rsize
                val = p_ptr[loc]; loc += 1
                for i in range(p):
                    if t - 1 - i < 0: val += p_ptr[loc] * backcast
                    else: r_lag = y_ptr[t - 1 - i] - mu; val += p_ptr[loc] * (r_lag * r_lag)
                    loc += 1
                for i in range(o):
                    if t - 1 - i < 0: val += p_ptr[loc] * 0.5 * backcast
                    else:
                        r_lag = y_ptr[t - 1 - i] - mu
                        if r_lag < 0.0: val += p_ptr[loc] * (r_lag * r_lag)
                    loc += 1
                for i in range(q):
                    if t - 1 - i < 0: val += p_ptr[loc] * backcast
                    else: lag_idx = <int>((t - 1 - i) % hist_len); val += p_ptr[loc] * var_hist[lag_idx * k + j]
                    loc += 1
                val = clamp_var(val, lb, ub)
                var_hist[h_idx * k + j] = val
                ld_ptr[j] = eval_log_dens(&dc, r, e2, val)
            if k == 1:
                total_ll += ld_ptr[0] if isfinite(ld_ptr[0]) else -INFINITY
            else:
                _hamilton_step_general(ld_ptr, trans_ptr, prob_ptr, NULL, NULL, &ll_t, k, joint_ptr)
                total_ll += ll_t
    finally:
        free(var_hist)
        if k > 16:
            free(prob_ptr)
    return total_ll


def filter_loglik_scalar(
    const double[::1] parameters,
    const double[::1] resids,
    int k,
    int p,
    int o,
    int q,
    double backcast,
    const double[:, ::1] var_bounds,
    int dist_id,
    const double[::1] dist_params,
):
    return filter_loglik_scalar_y(
        parameters, resids, 0.0, k, p, o, q, backcast, var_bounds, dist_id, dist_params
    )


def filter_full(
    const double[::1] parameters,
    const double[::1] resids,
    int k,
    int p,
    int o,
    int q,
    double backcast,
    const double[:, ::1] var_bounds,
    int dist_id,
    const double[::1] dist_params,
    bint compute_smooth,
    bint compute_ll_vec=True,
):
    cdef Py_ssize_t nobs = resids.shape[0]
    cdef int rsize = 1 + p + o + q
    cdef np.ndarray[np.float64_t, ndim=1] loglik = np.empty(nobs, dtype=np.float64) if compute_ll_vec else None
    cdef np.ndarray[np.float64_t, ndim=1] cvol = np.empty(nobs, dtype=np.float64)
    cdef np.ndarray[np.float64_t, ndim=2] predicted = np.empty((nobs, k), dtype=np.float64)
    cdef np.ndarray[np.float64_t, ndim=2] filtered = np.empty((nobs, k), dtype=np.float64)
    cdef np.ndarray[np.float64_t, ndim=2] variances = np.empty((nobs, k), dtype=np.float64)
    cdef np.ndarray[np.float64_t, ndim=2] trans_arr = np.empty((k, k), dtype=np.float64)
    cdef np.ndarray[np.float64_t, ndim=2] smoothed_arr = None
    cdef double* ll_ptr = <double*>loglik.data if compute_ll_vec else NULL
    cdef double* cv_ptr = <double*>cvol.data
    cdef double* pred_ptr = <double*>predicted.data
    cdef double* filt_ptr = <double*>filtered.data
    cdef double* var_ptr = <double*>variances.data
    cdef double* trans_ptr = <double*>trans_arr.data
    cdef const double* p_ptr = &parameters[0]
    cdef const double* r_ptr = &resids[0] if nobs > 0 else NULL
    cdef const double* vb_ptr = &var_bounds[0, 0] if nobs > 0 else NULL
    cdef DistPrecomp dc
    cdef double prob_stack[32]
    cdef double joint_stack[32]
    cdef double ld_stack[32]
    cdef double* prob_ptr = prob_stack
    cdef double* joint_ptr = joint_stack
    cdef double* ld_ptr = ld_stack
    cdef np.ndarray[np.float64_t, ndim=1] init_arr
    cdef Py_ssize_t t
    cdef int j, i, loc
    cdef double total_ll = 0.0, ll_t = 0.0, mix_v
    cdef double lb, ub, r, e2, e2_prev, val, r_lag
    cdef double s0, s1, s2, isig0, isig1, isig2, a0, a1, a2, q0, q1, q2, sc, d0, d1, d2, j0, j1, j2, c, f0, f1, f2
    cdef double om0, al0, be0, om1, al1, be1, om2, al2, be2
    cdef double p00, p01, p02, p10, p11, p12, p20, p21, p22
    cdef bint is_fin, use_fast_q

    fill_transition(&p_ptr[k * rsize], k, trans_ptr)
    if nobs == 0:
        if compute_smooth:
            smoothed_arr = np.empty((0, k), dtype=np.float64)
        return loglik, predicted, filtered, smoothed_arr, variances, trans_arr, 0.0, cvol

    init_dist_precomp(&dc, dist_id, &dist_params[0] if dist_params.shape[0] > 0 else NULL)
    use_fast_q = dc.valid_fast and (dist_id == 0 or dist_id == 1 or dist_id == 2)
    if k > 32:
        prob_ptr = <double*>malloc(3 * k * sizeof(double))
        joint_ptr = prob_ptr + k
        ld_ptr = prob_ptr + 2 * k

    try:
        if k > 32 or not _stationary_fast(trans_ptr, k, prob_ptr):
            if trans_arr is None:
                trans_arr = np.empty((k, k), dtype=np.float64)
                for j in range(k * k): (<double*>trans_arr.data)[j] = trans_ptr[j]
            init_arr = _lstsq_stationary(trans_arr)
            for j in range(k):
                prob_ptr[j] = init_arr[j]

        if (not compute_ll_vec) and p == 1 and o == 0 and q == 1 and (k == 2 or k == 3) and _fast_full_nollvec_g11(p_ptr, r_ptr, nobs, k, backcast, vb_ptr, &dc, trans_ptr, prob_ptr, var_ptr, pred_ptr, filt_ptr, cv_ptr, &total_ll):
            pass
        elif p == 1 and o == 0 and q == 1 and k == 2:
            om0 = p_ptr[0]; al0 = p_ptr[1]; be0 = p_ptr[2]
            om1 = p_ptr[3]; al1 = p_ptr[4]; be1 = p_ptr[5]
            p00 = trans_ptr[0]; p01 = trans_ptr[1]
            p10 = trans_ptr[2]; p11 = trans_ptr[3]
            a0 = prob_ptr[0]; a1 = prob_ptr[1]
            s0 = backcast; s1 = backcast; e2_prev = backcast
            for t in range(nobs):
                lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
                s0 = clamp_var(om0 + al0 * e2_prev + be0 * s0, lb, ub)
                s1 = clamp_var(om1 + al1 * e2_prev + be1 * s1, lb, ub)
                var_ptr[2 * t] = s0; var_ptr[2 * t + 1] = s1
                pred_ptr[2 * t] = a0; pred_ptr[2 * t + 1] = a1
                cv_ptr[t] = sqrt(a0 * s0 + a1 * s1)
                r = r_ptr[t]; e2 = r * r
                if use_fast_q and 1e-30 < s0 < 1e30 and 1e-30 < s1 < 1e30 and isfinite(e2):
                    isig0 = 1.0 / sqrt(s0); isig1 = 1.0 / sqrt(s1)
                    q0 = eval_q_fast(&dc, r, e2, s0, isig0)
                    q1 = eval_q_fast(&dc, r, e2, s1, isig1)
                    if isfinite(q0) and isfinite(q1):
                        if q0 >= q1:
                            sc = q0; d0 = isig0; d1 = isig1 * exp(q1 - q0)
                        else:
                            sc = q1; d0 = isig0 * exp(q0 - q1); d1 = isig1
                        j0 = a0 * d0; j1 = a1 * d1; c = j0 + j1
                        if c > 0.0:
                            f0 = j0 / c; f1 = j1 / c
                        else:
                            f0 = a0; f1 = a1; c = DBL_MIN
                        filt_ptr[2 * t] = f0; filt_ptr[2 * t + 1] = f1
                        ll_t = log(c) + sc + dc.c0
                        total_ll += ll_t
                        if compute_ll_vec: ll_ptr[t] = ll_t
                        a0 = f0 * p00 + f1 * p10
                        a1 = f0 * p01 + f1 * p11
                        e2_prev = e2
                        continue
                q0 = eval_log_dens(&dc, r, e2, s0)
                q1 = eval_log_dens(&dc, r, e2, s1)
                sc = NAN if (isnan(q0) or isnan(q1)) else (q0 if q0 >= q1 else q1)
                is_fin = isfinite(sc)
                if not is_fin: sc = 0.0
                d0 = exp(q0 - sc)
                if not isfinite(d0): d0 = 0.0
                d1 = exp(q1 - sc)
                if not isfinite(d1): d1 = 0.0
                j0 = a0 * d0; j1 = a1 * d1; c = j0 + j1
                if c > 0.0:
                    f0 = j0 / c; f1 = j1 / c
                else:
                    f0 = a0; f1 = a1; c = DBL_MIN
                filt_ptr[2 * t] = f0; filt_ptr[2 * t + 1] = f1
                ll_t = (log(c) + sc) if is_fin else -INFINITY
                total_ll += ll_t
                if compute_ll_vec: ll_ptr[t] = ll_t
                a0 = f0 * p00 + f1 * p10
                a1 = f0 * p01 + f1 * p11
                e2_prev = e2
        elif p == 1 and o == 0 and q == 1 and k == 3:
            om0 = p_ptr[0]; al0 = p_ptr[1]; be0 = p_ptr[2]
            om1 = p_ptr[3]; al1 = p_ptr[4]; be1 = p_ptr[5]
            om2 = p_ptr[6]; al2 = p_ptr[7]; be2 = p_ptr[8]
            p00 = trans_ptr[0]; p01 = trans_ptr[1]; p02 = trans_ptr[2]
            p10 = trans_ptr[3]; p11 = trans_ptr[4]; p12 = trans_ptr[5]
            p20 = trans_ptr[6]; p21 = trans_ptr[7]; p22 = trans_ptr[8]
            a0 = prob_ptr[0]; a1 = prob_ptr[1]; a2 = prob_ptr[2]
            s0 = backcast; s1 = backcast; s2 = backcast; e2_prev = backcast
            for t in range(nobs):
                lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
                s0 = clamp_var(om0 + al0 * e2_prev + be0 * s0, lb, ub)
                s1 = clamp_var(om1 + al1 * e2_prev + be1 * s1, lb, ub)
                s2 = clamp_var(om2 + al2 * e2_prev + be2 * s2, lb, ub)
                var_ptr[3 * t] = s0; var_ptr[3 * t + 1] = s1; var_ptr[3 * t + 2] = s2
                pred_ptr[3 * t] = a0; pred_ptr[3 * t + 1] = a1; pred_ptr[3 * t + 2] = a2
                cv_ptr[t] = sqrt(a0 * s0 + a1 * s1 + a2 * s2)
                r = r_ptr[t]; e2 = r * r
                if use_fast_q and 1e-30 < s0 < 1e30 and 1e-30 < s1 < 1e30 and 1e-30 < s2 < 1e30 and isfinite(e2):
                    isig0 = 1.0 / sqrt(s0); isig1 = 1.0 / sqrt(s1); isig2 = 1.0 / sqrt(s2)
                    q0 = eval_q_fast(&dc, r, e2, s0, isig0)
                    q1 = eval_q_fast(&dc, r, e2, s1, isig1)
                    q2 = eval_q_fast(&dc, r, e2, s2, isig2)
                    if isfinite(q0) and isfinite(q1) and isfinite(q2):
                        sc = q0
                        if q1 > sc: sc = q1
                        if q2 > sc: sc = q2
                        d0 = isig0 if q0 == sc else isig0 * exp(q0 - sc)
                        d1 = isig1 if q1 == sc else isig1 * exp(q1 - sc)
                        d2 = isig2 if q2 == sc else isig2 * exp(q2 - sc)
                        j0 = a0 * d0; j1 = a1 * d1; j2 = a2 * d2
                        c = j0 + j1 + j2
                        if c > 0.0:
                            f0 = j0 / c; f1 = j1 / c; f2 = j2 / c
                        else:
                            f0 = a0; f1 = a1; f2 = a2; c = DBL_MIN
                        filt_ptr[3 * t] = f0; filt_ptr[3 * t + 1] = f1; filt_ptr[3 * t + 2] = f2
                        ll_t = log(c) + sc + dc.c0
                        total_ll += ll_t
                        if compute_ll_vec: ll_ptr[t] = ll_t
                        a0 = f0 * p00 + f1 * p10 + f2 * p20
                        a1 = f0 * p01 + f1 * p11 + f2 * p21
                        a2 = f0 * p02 + f1 * p12 + f2 * p22
                        e2_prev = e2
                        continue
                q0 = eval_log_dens(&dc, r, e2, s0)
                q1 = eval_log_dens(&dc, r, e2, s1)
                q2 = eval_log_dens(&dc, r, e2, s2)
                if isnan(q0) or isnan(q1) or isnan(q2):
                    sc = NAN
                else:
                    sc = q0
                    if q1 > sc: sc = q1
                    if q2 > sc: sc = q2
                is_fin = isfinite(sc)
                if not is_fin: sc = 0.0
                d0 = exp(q0 - sc)
                if not isfinite(d0): d0 = 0.0
                d1 = exp(q1 - sc)
                if not isfinite(d1): d1 = 0.0
                d2 = exp(q2 - sc)
                if not isfinite(d2): d2 = 0.0
                j0 = a0 * d0; j1 = a1 * d1; j2 = a2 * d2
                c = j0 + j1 + j2
                if c > 0.0:
                    f0 = j0 / c; f1 = j1 / c; f2 = j2 / c
                else:
                    f0 = a0; f1 = a1; f2 = a2; c = DBL_MIN
                filt_ptr[3 * t] = f0; filt_ptr[3 * t + 1] = f1; filt_ptr[3 * t + 2] = f2
                ll_t = (log(c) + sc) if is_fin else -INFINITY
                total_ll += ll_t
                if compute_ll_vec: ll_ptr[t] = ll_t
                a0 = f0 * p00 + f1 * p10 + f2 * p20
                a1 = f0 * p01 + f1 * p11 + f2 * p21
                a2 = f0 * p02 + f1 * p12 + f2 * p22
                e2_prev = e2
        else:
            for t in range(nobs):
                lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
                r = r_ptr[t]; e2 = r * r
                mix_v = 0.0
                for j in range(k):
                    loc = j * rsize
                    val = p_ptr[loc]
                    loc += 1
                    for i in range(p):
                        if t - 1 - i < 0: val += p_ptr[loc] * backcast
                        else: r_lag = r_ptr[t - 1 - i]; val += p_ptr[loc] * (r_lag * r_lag)
                        loc += 1
                    for i in range(o):
                        if t - 1 - i < 0: val += p_ptr[loc] * 0.5 * backcast
                        else:
                            r_lag = r_ptr[t - 1 - i]
                            if r_lag < 0.0: val += p_ptr[loc] * (r_lag * r_lag)
                        loc += 1
                    for i in range(q):
                        if t - 1 - i < 0: val += p_ptr[loc] * backcast
                        else: val += p_ptr[loc] * var_ptr[(t - 1 - i) * k + j]
                        loc += 1
                    val = clamp_var(val, lb, ub)
                    var_ptr[t * k + j] = val
                    ld_ptr[j] = eval_log_dens(&dc, r, e2, val)
                    mix_v += (1.0 if k == 1 else prob_ptr[j]) * val
                cv_ptr[t] = sqrt(mix_v)
                if k == 1:
                    pred_ptr[t] = 1.0
                    filt_ptr[t] = 1.0
                    ll_t = ld_ptr[0] if isfinite(ld_ptr[0]) else -INFINITY
                    if compute_ll_vec: ll_ptr[t] = ll_t
                    total_ll += ll_t
                else:
                    _hamilton_step_general(
                        ld_ptr,
                        trans_ptr,
                        prob_ptr,
                        &pred_ptr[t * k],
                        &filt_ptr[t * k],
                        &ll_t,
                        k,
                        joint_ptr,
                    )
                    if compute_ll_vec: ll_ptr[t] = ll_t
                    total_ll += ll_t
    finally:
        if k > 32:
            free(prob_ptr)

    if compute_smooth:
        smoothed_arr = np.empty((nobs, k), dtype=np.float64)
        _kim_smoother_core(filt_ptr, pred_ptr, trans_ptr, <double*>smoothed_arr.data, nobs, k)

    return loglik, predicted, filtered, smoothed_arr, variances, trans_arr, total_ll, cvol


cdef void _grad_free_from_adjoints(
    const double* free_in,
    int k,
    const double* bar_trans,
    const double* bar_pi,
    double* grad_free,
) noexcept nogil:
    cdef int a, b, i, j, col, piv
    cdef double trans[32 * 32]
    cdef double pi[32]
    cdef double mat[32 * 33]
    cdef double u[32]
    cdef double dot_pb = 0.0, max_val, tmp, factor, acc, row_sum
    cdef bint row_unclipped

    if k <= 1 or k > 32:
        return

    fill_transition(free_in, k, trans)
    if not _stationary_fast(trans, k, pi):
        for a in range(k):
            for b in range(k - 1):
                grad_free[a * (k - 1) + b] = bar_trans[a * k + b] - bar_trans[a * k + (k - 1)]
        return

    for i in range(k):
        dot_pb += pi[i] * bar_pi[i]

    for i in range(k):
        for j in range(k):
            mat[i * (k + 1) + j] = (1.0 if i == j else 0.0) - trans[i * k + j] + pi[j]
        mat[i * (k + 1) + k] = bar_pi[i] - dot_pb

    for col in range(k):
        piv = col
        max_val = fabs(mat[col * (k + 1) + col])
        for i in range(col + 1, k):
            if fabs(mat[i * (k + 1) + col]) > max_val:
                max_val = fabs(mat[i * (k + 1) + col])
                piv = i
        if not isfinite(max_val) or max_val <= 1e-13:
            for i in range(k):
                u[i] = 0.0
            break
        if piv != col:
            for j in range(col, k + 1):
                tmp = mat[col * (k + 1) + j]
                mat[col * (k + 1) + j] = mat[piv * (k + 1) + j]
                mat[piv * (k + 1) + j] = tmp
        for i in range(col + 1, k):
            factor = mat[i * (k + 1) + col] / mat[col * (k + 1) + col]
            for j in range(col, k + 1):
                mat[i * (k + 1) + j] -= factor * mat[col * (k + 1) + j]
    else:
        for i in range(k - 1, -1, -1):
            acc = mat[i * (k + 1) + k]
            for j in range(i + 1, k):
                acc -= mat[i * (k + 1) + j] * u[j]
            u[i] = acc / mat[i * (k + 1) + i]

    for a in range(k):
        row_sum = 0.0
        row_unclipped = True
        for b in range(k - 1):
            if free_in[a * (k - 1) + b] < -1e-12 or free_in[a * (k - 1) + b] > 1.0 + 1e-12:
                row_unclipped = False
            row_sum += free_in[a * (k - 1) + b]
        if row_unclipped and row_sum <= 1.0 + 1e-12:
            acc = bar_trans[a * k + (k - 1)] + pi[a] * u[k - 1]
            for b in range(k - 1):
                grad_free[a * (k - 1) + b] = (bar_trans[a * k + b] + pi[a] * u[b]) - acc
        else:
            acc = 0.0
            for b in range(k - 1):
                acc += trans[a * k + b] * (bar_trans[a * k + b] + pi[a] * u[b])
            for b in range(k - 1):
                if 0.0 <= free_in[a * (k - 1) + b] <= 1.0 and row_sum > 0.0:
                    grad_free[a * (k - 1) + b] = ((bar_trans[a * k + b] + pi[a] * u[b]) - acc) / row_sum
                else:
                    grad_free[a * (k - 1) + b] = 0.0


cdef void _grad_dp_from_adjoints(
    int dist_id,
    const double[::1] dp,
    double bar_c0,
    double bar_half_dfp1,
    double bar_dfm2,
    double bar_const_a,
    double bar_const_b,
    double bar_lam_eff,
    double bar_ged_nu,
    double bar_ged_c,
    double* grad_dp,
) noexcept nogil:
    cdef int kd = <int>dp.shape[0]
    cdef int idx, s_idx
    cdef double h = 1e-6, inv_12h = 1.0 / (12.0 * h)
    cdef double dp_buf[4]
    cdef double orig_v
    cdef double vals[4]
    cdef double mults[4]
    cdef DistPrecomp dc_tmp

    if dist_id <= 0 or kd == 0:
        return
    mults[0] = -2.0; mults[1] = -1.0; mults[2] = 1.0; mults[3] = 2.0
    for idx in range(kd):
        dp_buf[idx] = dp[idx]
    for idx in range(kd):
        orig_v = dp_buf[idx]
        for s_idx in range(4):
            dp_buf[idx] = orig_v + mults[s_idx] * h
            init_dist_precomp(&dc_tmp, dist_id, dp_buf)
            vals[s_idx] = (
                bar_c0 * dc_tmp.c0
                + bar_half_dfp1 * dc_tmp.half_dfp1
                + bar_dfm2 * dc_tmp.dfm2
                + bar_const_a * dc_tmp.const_a
                + bar_const_b * dc_tmp.const_b
                + bar_lam_eff * dc_tmp.lam_eff
                + bar_ged_nu * dc_tmp.ged_nu
                + bar_ged_c * dc_tmp.ged_c
            )
        dp_buf[idx] = orig_v
        grad_dp[idx] = (vals[0] - 8.0 * vals[1] + 8.0 * vals[2] - vals[3]) * inv_12h



cdef int _fast_grad_g11(
    const double* p_ptr,
    const double* y_ptr,
    double mu,
    Py_ssize_t nobs,
    int k,
    double backcast,
    const double* vb_ptr,
    const DistPrecomp* dc,
    const double* trans_ptr,
    const double* init_prob,
    double* work_mem,
    double* gvp_ptr,
    double* bar_trans_ptr,
    double* bar_pi_out,
    double* bar_c0_out,
    double* bar_hdf_out,
    double* bar_dfm_out,
    double* bar_ca_out,
    double* bar_cb_out,
    double* bar_lam_out,
    double* total_ll_out,
    double* grad_mu_out,
    double* gr_ptr,
) noexcept nogil:
    """
    Ultra-fast unrolled forward + adjoint pass for GARCH(1,0,1), k in (2, 3), dist_id in (0, 2).
    Returns 1 if all steps took the finite normal-range fast path, 0 if fallback needed.
    """
    cdef int dist_id = dc.dist_id
    cdef double* var_ptr = work_mem
    cdef double* filt_ptr = work_mem + nobs * k
    cdef double* dcr_ptr = work_mem + 2 * nobs * k
    cdef double* isig_ptr = work_mem + 3 * nobs * k
    cdef double* logd_ptr = work_mem + 4 * nobs * k
    cdef Py_ssize_t t
    cdef double om0, al0, be0, om1, al1, be1, om2, al2, be2
    cdef double p00, p01, p02, p10, p11, p12, p20, p21, p22
    cdef double a0, a1, a2, s0, s1, s2, e2_prev, lb, ub, r, e2, r_lag
    cdef double isig0, isig1, isig2, q0, q1, q2, lg0, lg1, lg2, sc, d0, d1, d2, j0, j1, j2, c, inv_c, f0, f1, f2
    cdef double z, w, sgn, inv_kap, tv, u, q_val, inv_D, g_tv, g_z
    cdef double total_ll = 0.0, sum_sc = 0.0, prod_c = 1.0, log_prod = 0.0
    cdef double ba0 = 0.0, ba1 = 0.0, ba2 = 0.0
    cdef double bf0, bf1, bf2, dot_fn, bt0, bt1, bt2, bld0, bld1, bld2
    cdef double fut0 = 0.0, fut1 = 0.0, fut2 = 0.0, next_ge2 = 0.0, cur_ge2, gr_t, g_mu = 0.0
    cdef double g00 = 0.0, g01 = 0.0, g02 = 0.0, g10 = 0.0, g11_v = 0.0, g12 = 0.0, g20 = 0.0, g21 = 0.0, g22 = 0.0
    cdef double bt00 = 0.0, bt01 = 0.0, bt02 = 0.0, bt10 = 0.0, bt11 = 0.0, bt12 = 0.0, bt20 = 0.0, bt21 = 0.0, bt22 = 0.0
    cdef double bc0 = 0.0, bhdf = 0.0, bdfm = 0.0, bca = 0.0, bcb = 0.0, blam = 0.0
    cdef double bs2, gs2, raw_v, inv_s2
    cdef double c0_d = dc.c0, hdf = dc.half_dfp1, inv_dfm = dc.inv_dfm2, cb = dc.const_b, ca = dc.const_a, aob = dc.a_over_b, ikp = dc.inv_kap_pos, ikn = dc.inv_kap_neg

    if not dc.valid_fast or (dist_id != 0 and dist_id != 2):
        return 0

    if k == 2:
        om0 = p_ptr[0]; al0 = p_ptr[1]; be0 = p_ptr[2]
        om1 = p_ptr[3]; al1 = p_ptr[4]; be1 = p_ptr[5]
        p00 = trans_ptr[0]; p01 = trans_ptr[1]
        p10 = trans_ptr[2]; p11 = trans_ptr[3]
        a0 = init_prob[0]; a1 = init_prob[1]
        s0 = backcast; s1 = backcast; e2_prev = backcast
        if dist_id == 0:
            for t in range(nobs):
                lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
                s0 = clamp_var(om0 + al0 * e2_prev + be0 * s0, lb, ub)
                s1 = clamp_var(om1 + al1 * e2_prev + be1 * s1, lb, ub)
                r = y_ptr[t] - mu; e2 = r * r
                if not (1e-30 < s0 < 1e30 and 1e-30 < s1 < 1e30 and isfinite(e2)):
                    return 0
                var_ptr[2 * t] = s0; var_ptr[2 * t + 1] = s1
                isig0 = 1.0 / sqrt(s0); isig1 = 1.0 / sqrt(s1)
                isig_ptr[2 * t] = isig0; isig_ptr[2 * t + 1] = isig1
                q0 = -0.5 * e2 * (isig0 * isig0)
                q1 = -0.5 * e2 * (isig1 * isig1)
                if q0 >= q1:
                    sc = q0; d0 = isig0; d1 = isig1 * exp(q1 - q0)
                else:
                    sc = q1; d0 = isig0 * exp(q0 - q1); d1 = isig1
                j0 = a0 * d0; j1 = a1 * d1; c = j0 + j1
                if not (c > 0.0): return 0
                inv_c = 1.0 / c
                f0 = j0 * inv_c; f1 = j1 * inv_c
                filt_ptr[2 * t] = f0; filt_ptr[2 * t + 1] = f1
                dcr_ptr[2 * t] = d0 * inv_c; dcr_ptr[2 * t + 1] = d1 * inv_c
                sum_sc += sc; prod_c *= c
                if not (1e-80 < prod_c < 1e80): log_prod += log(prod_c); prod_c = 1.0
                a0 = f0 * p00 + f1 * p10
                a1 = f0 * p01 + f1 * p11
                e2_prev = e2
            for t in range(nobs - 1, -1, -1):
                lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
                r = y_ptr[t] - mu; e2 = r * r
                f0 = filt_ptr[2 * t]; f1 = filt_ptr[2 * t + 1]
                if t < nobs - 1:
                    bf0 = p00 * ba0 + p01 * ba1
                    bf1 = p10 * ba0 + p11 * ba1
                    bt00 += f0 * ba0; bt01 += f0 * ba1
                    bt10 += f1 * ba0; bt11 += f1 * ba1
                else:
                    bf0 = 0.0; bf1 = 0.0
                dot_fn = f0 * bf0 + f1 * bf1
                bt0 = 1.0 + bf0 - dot_fn; bt1 = 1.0 + bf1 - dot_fn
                bld0 = f0 * bt0; bld1 = f1 * bt1
                ba0 = dcr_ptr[2 * t] * bt0; ba1 = dcr_ptr[2 * t + 1] * bt1
                gr_t = 2.0 * r * next_ge2
                cur_ge2 = 0.0
                # Regime 0
                s0 = var_ptr[2 * t]; isig0 = isig_ptr[2 * t]; inv_s2 = isig0 * isig0
                bs2 = bld0 * 0.5 * (e2 * inv_s2 - 1.0) * inv_s2
                gr_t -= bld0 * r * inv_s2
                gs2 = bs2 + fut0
                if s0 <= lb or s0 >= ub:
                    raw_v = om0 + al0 * (backcast if t == 0 else (y_ptr[t - 1] - mu) * (y_ptr[t - 1] - mu)) + be0 * (backcast if t == 0 else var_ptr[2 * (t - 1)])
                    if raw_v < lb or raw_v > DBL_MAX: gs2 = 0.0
                    elif raw_v > ub: gs2 *= ub / raw_v
                g00 += gs2
                if t == 0:
                    g01 += gs2 * backcast; g02 += gs2 * backcast
                else:
                    r_lag = y_ptr[t - 1] - mu
                    g01 += gs2 * (r_lag * r_lag); cur_ge2 += gs2 * al0
                    g02 += gs2 * var_ptr[2 * (t - 1)]; fut0 = gs2 * be0
                # Regime 1
                s1 = var_ptr[2 * t + 1]; isig1 = isig_ptr[2 * t + 1]; inv_s2 = isig1 * isig1
                bs2 = bld1 * 0.5 * (e2 * inv_s2 - 1.0) * inv_s2
                gr_t -= bld1 * r * inv_s2
                gs2 = bs2 + fut1
                if s1 <= lb or s1 >= ub:
                    raw_v = om1 + al1 * (backcast if t == 0 else (y_ptr[t - 1] - mu) * (y_ptr[t - 1] - mu)) + be1 * (backcast if t == 0 else var_ptr[2 * (t - 1) + 1])
                    if raw_v < lb or raw_v > DBL_MAX: gs2 = 0.0
                    elif raw_v > ub: gs2 *= ub / raw_v
                g10 += gs2
                if t == 0:
                    g11_v += gs2 * backcast; g12 += gs2 * backcast
                else:
                    r_lag = y_ptr[t - 1] - mu
                    g11_v += gs2 * (r_lag * r_lag); cur_ge2 += gs2 * al1
                    g12 += gs2 * var_ptr[2 * (t - 1) + 1]; fut1 = gs2 * be1
                next_ge2 = cur_ge2
                if gr_ptr != NULL: gr_ptr[t] = gr_t
                else: g_mu += gr_t
        else:  # dist_id == 2, k == 2
            for t in range(nobs):
                lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
                s0 = clamp_var(om0 + al0 * e2_prev + be0 * s0, lb, ub)
                s1 = clamp_var(om1 + al1 * e2_prev + be1 * s1, lb, ub)
                r = y_ptr[t] - mu; e2 = r * r
                if not (1e-30 < s0 < 1e30 and 1e-30 < s1 < 1e30 and isfinite(e2)): return 0
                var_ptr[2 * t] = s0; var_ptr[2 * t + 1] = s1
                isig0 = 1.0 / sqrt(s0); isig1 = 1.0 / sqrt(s1)
                isig_ptr[2 * t] = isig0; isig_ptr[2 * t + 1] = isig1
                z = r * isig0; w = z + aob
                inv_kap = ikp if w > 0.0 else (ikn if w < 0.0 else 1.0)
                tv = (cb * z + ca) * inv_kap; lg0 = log1p((tv * tv) * inv_dfm)
                logd_ptr[2 * t] = lg0; q0 = -hdf * lg0
                z = r * isig1; w = z + aob
                inv_kap = ikp if w > 0.0 else (ikn if w < 0.0 else 1.0)
                tv = (cb * z + ca) * inv_kap; lg1 = log1p((tv * tv) * inv_dfm)
                logd_ptr[2 * t + 1] = lg1; q1 = -hdf * lg1
                if not (isfinite(q0) and isfinite(q1)): return 0
                if q0 >= q1:
                    sc = q0; d0 = isig0; d1 = isig1 * exp(q1 - q0)
                else:
                    sc = q1; d0 = isig0 * exp(q0 - q1); d1 = isig1
                j0 = a0 * d0; j1 = a1 * d1; c = j0 + j1
                if not (c > 0.0): return 0
                inv_c = 1.0 / c
                f0 = j0 * inv_c; f1 = j1 * inv_c
                filt_ptr[2 * t] = f0; filt_ptr[2 * t + 1] = f1
                dcr_ptr[2 * t] = d0 * inv_c; dcr_ptr[2 * t + 1] = d1 * inv_c
                sum_sc += sc; prod_c *= c
                if not (1e-80 < prod_c < 1e80): log_prod += log(prod_c); prod_c = 1.0
                a0 = f0 * p00 + f1 * p10; a1 = f0 * p01 + f1 * p11
                e2_prev = e2
            for t in range(nobs - 1, -1, -1):
                lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
                r = y_ptr[t] - mu
                f0 = filt_ptr[2 * t]; f1 = filt_ptr[2 * t + 1]
                if t < nobs - 1:
                    bf0 = p00 * ba0 + p01 * ba1; bf1 = p10 * ba0 + p11 * ba1
                    bt00 += f0 * ba0; bt01 += f0 * ba1; bt10 += f1 * ba0; bt11 += f1 * ba1
                else:
                    bf0 = 0.0; bf1 = 0.0
                dot_fn = f0 * bf0 + f1 * bf1
                bt0 = 1.0 + bf0 - dot_fn; bt1 = 1.0 + bf1 - dot_fn
                bld0 = f0 * bt0; bld1 = f1 * bt1
                ba0 = dcr_ptr[2 * t] * bt0; ba1 = dcr_ptr[2 * t + 1] * bt1
                gr_t = 2.0 * r * next_ge2; cur_ge2 = 0.0
                # Regime 0
                s0 = var_ptr[2 * t]; isig0 = isig_ptr[2 * t]; inv_s2 = isig0 * isig0
                z = r * isig0; w = z + aob
                if w > 0.0: sgn = 1.0; inv_kap = ikp
                elif w < 0.0: sgn = -1.0; inv_kap = ikn
                else: sgn = 0.0; inv_kap = 1.0
                tv = (cb * z + ca) * inv_kap; u = tv * tv; q_val = u * inv_dfm; inv_D = 1.0 / (1.0 + q_val)
                g_tv = -bld0 * 2.0 * hdf * tv * inv_D * inv_dfm; g_z = g_tv * cb * inv_kap
                gr_t += g_z * isig0; bs2 = -0.5 * (bld0 + g_z * z) * inv_s2
                bc0 += bld0; bhdf -= bld0 * logd_ptr[2 * t]; bdfm += bld0 * hdf * q_val * inv_D * inv_dfm
                bcb += g_tv * z * inv_kap; bca += g_tv * inv_kap; blam -= g_tv * tv * sgn * inv_kap
                gs2 = bs2 + fut0
                if s0 <= lb or s0 >= ub:
                    raw_v = om0 + al0 * (backcast if t == 0 else (y_ptr[t - 1] - mu) * (y_ptr[t - 1] - mu)) + be0 * (backcast if t == 0 else var_ptr[2 * (t - 1)])
                    if raw_v < lb or raw_v > DBL_MAX: gs2 = 0.0
                    elif raw_v > ub: gs2 *= ub / raw_v
                g00 += gs2
                if t == 0: g01 += gs2 * backcast; g02 += gs2 * backcast
                else:
                    r_lag = y_ptr[t - 1] - mu; g01 += gs2 * (r_lag * r_lag); cur_ge2 += gs2 * al0
                    g02 += gs2 * var_ptr[2 * (t - 1)]; fut0 = gs2 * be0
                # Regime 1
                s1 = var_ptr[2 * t + 1]; isig1 = isig_ptr[2 * t + 1]; inv_s2 = isig1 * isig1
                z = r * isig1; w = z + aob
                if w > 0.0: sgn = 1.0; inv_kap = ikp
                elif w < 0.0: sgn = -1.0; inv_kap = ikn
                else: sgn = 0.0; inv_kap = 1.0
                tv = (cb * z + ca) * inv_kap; u = tv * tv; q_val = u * inv_dfm; inv_D = 1.0 / (1.0 + q_val)
                g_tv = -bld1 * 2.0 * hdf * tv * inv_D * inv_dfm; g_z = g_tv * cb * inv_kap
                gr_t += g_z * isig1; bs2 = -0.5 * (bld1 + g_z * z) * inv_s2
                bc0 += bld1; bhdf -= bld1 * logd_ptr[2 * t + 1]; bdfm += bld1 * hdf * q_val * inv_D * inv_dfm
                bcb += g_tv * z * inv_kap; bca += g_tv * inv_kap; blam -= g_tv * tv * sgn * inv_kap
                gs2 = bs2 + fut1
                if s1 <= lb or s1 >= ub:
                    raw_v = om1 + al1 * (backcast if t == 0 else (y_ptr[t - 1] - mu) * (y_ptr[t - 1] - mu)) + be1 * (backcast if t == 0 else var_ptr[2 * (t - 1) + 1])
                    if raw_v < lb or raw_v > DBL_MAX: gs2 = 0.0
                    elif raw_v > ub: gs2 *= ub / raw_v
                g10 += gs2
                if t == 0: g11_v += gs2 * backcast; g12 += gs2 * backcast
                else:
                    r_lag = y_ptr[t - 1] - mu; g11_v += gs2 * (r_lag * r_lag); cur_ge2 += gs2 * al1
                    g12 += gs2 * var_ptr[2 * (t - 1) + 1]; fut1 = gs2 * be1
                next_ge2 = cur_ge2
                if gr_ptr != NULL: gr_ptr[t] = gr_t
                else: g_mu += gr_t
        gvp_ptr[0] = g00; gvp_ptr[1] = g01; gvp_ptr[2] = g02
        gvp_ptr[3] = g10; gvp_ptr[4] = g11_v; gvp_ptr[5] = g12
        bar_trans_ptr[0] = bt00; bar_trans_ptr[1] = bt01; bar_trans_ptr[2] = bt10; bar_trans_ptr[3] = bt11
        bar_pi_out[0] = ba0; bar_pi_out[1] = ba1
        bar_c0_out[0] = bc0; bar_hdf_out[0] = bhdf; bar_dfm_out[0] = bdfm
        bar_ca_out[0] = bca; bar_cb_out[0] = bcb; bar_lam_out[0] = blam
        total_ll_out[0] = log_prod + log(prod_c) + sum_sc + <double>nobs * c0_d; grad_mu_out[0] = g_mu
        return 1

    if k == 3:
        om0 = p_ptr[0]; al0 = p_ptr[1]; be0 = p_ptr[2]
        om1 = p_ptr[3]; al1 = p_ptr[4]; be1 = p_ptr[5]
        om2 = p_ptr[6]; al2 = p_ptr[7]; be2 = p_ptr[8]
        p00 = trans_ptr[0]; p01 = trans_ptr[1]; p02 = trans_ptr[2]
        p10 = trans_ptr[3]; p11 = trans_ptr[4]; p12 = trans_ptr[5]
        p20 = trans_ptr[6]; p21 = trans_ptr[7]; p22 = trans_ptr[8]
        a0 = init_prob[0]; a1 = init_prob[1]; a2 = init_prob[2]
        s0 = backcast; s1 = backcast; s2 = backcast; e2_prev = backcast
        if dist_id == 0:
            for t in range(nobs):
                lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
                s0 = clamp_var(om0 + al0 * e2_prev + be0 * s0, lb, ub)
                s1 = clamp_var(om1 + al1 * e2_prev + be1 * s1, lb, ub)
                s2 = clamp_var(om2 + al2 * e2_prev + be2 * s2, lb, ub)
                r = y_ptr[t] - mu; e2 = r * r
                if not (1e-30 < s0 < 1e30 and 1e-30 < s1 < 1e30 and 1e-30 < s2 < 1e30 and isfinite(e2)): return 0
                var_ptr[3 * t] = s0; var_ptr[3 * t + 1] = s1; var_ptr[3 * t + 2] = s2
                isig0 = 1.0 / sqrt(s0); isig1 = 1.0 / sqrt(s1); isig2 = 1.0 / sqrt(s2)
                isig_ptr[3 * t] = isig0; isig_ptr[3 * t + 1] = isig1; isig_ptr[3 * t + 2] = isig2
                q0 = -0.5 * e2 * (isig0 * isig0)
                q1 = -0.5 * e2 * (isig1 * isig1)
                q2 = -0.5 * e2 * (isig2 * isig2)
                sc = q0
                if q1 > sc: sc = q1
                if q2 > sc: sc = q2
                d0 = isig0 if q0 == sc else isig0 * exp(q0 - sc)
                d1 = isig1 if q1 == sc else isig1 * exp(q1 - sc)
                d2 = isig2 if q2 == sc else isig2 * exp(q2 - sc)
                j0 = a0 * d0; j1 = a1 * d1; j2 = a2 * d2; c = j0 + j1 + j2
                if not (c > 0.0): return 0
                inv_c = 1.0 / c
                f0 = j0 * inv_c; f1 = j1 * inv_c; f2 = j2 * inv_c
                filt_ptr[3 * t] = f0; filt_ptr[3 * t + 1] = f1; filt_ptr[3 * t + 2] = f2
                dcr_ptr[3 * t] = d0 * inv_c; dcr_ptr[3 * t + 1] = d1 * inv_c; dcr_ptr[3 * t + 2] = d2 * inv_c
                sum_sc += sc; prod_c *= c
                if not (1e-80 < prod_c < 1e80): log_prod += log(prod_c); prod_c = 1.0
                a0 = f0 * p00 + f1 * p10 + f2 * p20
                a1 = f0 * p01 + f1 * p11 + f2 * p21
                a2 = f0 * p02 + f1 * p12 + f2 * p22
                e2_prev = e2
            for t in range(nobs - 1, -1, -1):
                lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
                r = y_ptr[t] - mu; e2 = r * r
                f0 = filt_ptr[3 * t]; f1 = filt_ptr[3 * t + 1]; f2 = filt_ptr[3 * t + 2]
                if t < nobs - 1:
                    bf0 = p00 * ba0 + p01 * ba1 + p02 * ba2
                    bf1 = p10 * ba0 + p11 * ba1 + p12 * ba2
                    bf2 = p20 * ba0 + p21 * ba1 + p22 * ba2
                    bt00 += f0 * ba0; bt01 += f0 * ba1; bt02 += f0 * ba2
                    bt10 += f1 * ba0; bt11 += f1 * ba1; bt12 += f1 * ba2
                    bt20 += f2 * ba0; bt21 += f2 * ba1; bt22 += f2 * ba2
                else:
                    bf0 = 0.0; bf1 = 0.0; bf2 = 0.0
                dot_fn = f0 * bf0 + f1 * bf1 + f2 * bf2
                bt0 = 1.0 + bf0 - dot_fn; bt1 = 1.0 + bf1 - dot_fn; bt2 = 1.0 + bf2 - dot_fn
                bld0 = f0 * bt0; bld1 = f1 * bt1; bld2 = f2 * bt2
                ba0 = dcr_ptr[3 * t] * bt0; ba1 = dcr_ptr[3 * t + 1] * bt1; ba2 = dcr_ptr[3 * t + 2] * bt2
                gr_t = 2.0 * r * next_ge2; cur_ge2 = 0.0
                # R0
                s0 = var_ptr[3 * t]; isig0 = isig_ptr[3 * t]; inv_s2 = isig0 * isig0
                bs2 = bld0 * 0.5 * (e2 * inv_s2 - 1.0) * inv_s2; gr_t -= bld0 * r * inv_s2
                gs2 = bs2 + fut0
                if s0 <= lb or s0 >= ub:
                    raw_v = om0 + al0 * (backcast if t == 0 else (y_ptr[t - 1] - mu) * (y_ptr[t - 1] - mu)) + be0 * (backcast if t == 0 else var_ptr[3 * (t - 1)])
                    if raw_v < lb or raw_v > DBL_MAX: gs2 = 0.0
                    elif raw_v > ub: gs2 *= ub / raw_v
                g00 += gs2
                if t == 0: g01 += gs2 * backcast; g02 += gs2 * backcast
                else:
                    r_lag = y_ptr[t - 1] - mu; g01 += gs2 * (r_lag * r_lag); cur_ge2 += gs2 * al0
                    g02 += gs2 * var_ptr[3 * (t - 1)]; fut0 = gs2 * be0
                # R1
                s1 = var_ptr[3 * t + 1]; isig1 = isig_ptr[3 * t + 1]; inv_s2 = isig1 * isig1
                bs2 = bld1 * 0.5 * (e2 * inv_s2 - 1.0) * inv_s2; gr_t -= bld1 * r * inv_s2
                gs2 = bs2 + fut1
                if s1 <= lb or s1 >= ub:
                    raw_v = om1 + al1 * (backcast if t == 0 else (y_ptr[t - 1] - mu) * (y_ptr[t - 1] - mu)) + be1 * (backcast if t == 0 else var_ptr[3 * (t - 1) + 1])
                    if raw_v < lb or raw_v > DBL_MAX: gs2 = 0.0
                    elif raw_v > ub: gs2 *= ub / raw_v
                g10 += gs2
                if t == 0: g11_v += gs2 * backcast; g12 += gs2 * backcast
                else:
                    r_lag = y_ptr[t - 1] - mu; g11_v += gs2 * (r_lag * r_lag); cur_ge2 += gs2 * al1
                    g12 += gs2 * var_ptr[3 * (t - 1) + 1]; fut1 = gs2 * be1
                # R2
                s2 = var_ptr[3 * t + 2]; isig2 = isig_ptr[3 * t + 2]; inv_s2 = isig2 * isig2
                bs2 = bld2 * 0.5 * (e2 * inv_s2 - 1.0) * inv_s2; gr_t -= bld2 * r * inv_s2
                gs2 = bs2 + fut2
                if s2 <= lb or s2 >= ub:
                    raw_v = om2 + al2 * (backcast if t == 0 else (y_ptr[t - 1] - mu) * (y_ptr[t - 1] - mu)) + be2 * (backcast if t == 0 else var_ptr[3 * (t - 1) + 2])
                    if raw_v < lb or raw_v > DBL_MAX: gs2 = 0.0
                    elif raw_v > ub: gs2 *= ub / raw_v
                g20 += gs2
                if t == 0: g21 += gs2 * backcast; g22 += gs2 * backcast
                else:
                    r_lag = y_ptr[t - 1] - mu; g21 += gs2 * (r_lag * r_lag); cur_ge2 += gs2 * al2
                    g22 += gs2 * var_ptr[3 * (t - 1) + 2]; fut2 = gs2 * be2
                next_ge2 = cur_ge2
                if gr_ptr != NULL: gr_ptr[t] = gr_t
                else: g_mu += gr_t
        else:  # dist_id == 2, k == 3
            for t in range(nobs):
                lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
                s0 = clamp_var(om0 + al0 * e2_prev + be0 * s0, lb, ub)
                s1 = clamp_var(om1 + al1 * e2_prev + be1 * s1, lb, ub)
                s2 = clamp_var(om2 + al2 * e2_prev + be2 * s2, lb, ub)
                r = y_ptr[t] - mu; e2 = r * r
                if not (1e-30 < s0 < 1e30 and 1e-30 < s1 < 1e30 and 1e-30 < s2 < 1e30 and isfinite(e2)): return 0
                var_ptr[3 * t] = s0; var_ptr[3 * t + 1] = s1; var_ptr[3 * t + 2] = s2
                isig0 = 1.0 / sqrt(s0); isig1 = 1.0 / sqrt(s1); isig2 = 1.0 / sqrt(s2)
                isig_ptr[3 * t] = isig0; isig_ptr[3 * t + 1] = isig1; isig_ptr[3 * t + 2] = isig2
                z = r * isig0; w = z + aob
                inv_kap = ikp if w > 0.0 else (ikn if w < 0.0 else 1.0)
                tv = (cb * z + ca) * inv_kap; lg0 = log1p((tv * tv) * inv_dfm)
                logd_ptr[3 * t] = lg0; q0 = -hdf * lg0
                z = r * isig1; w = z + aob
                inv_kap = ikp if w > 0.0 else (ikn if w < 0.0 else 1.0)
                tv = (cb * z + ca) * inv_kap; lg1 = log1p((tv * tv) * inv_dfm)
                logd_ptr[3 * t + 1] = lg1; q1 = -hdf * lg1
                z = r * isig2; w = z + aob
                inv_kap = ikp if w > 0.0 else (ikn if w < 0.0 else 1.0)
                tv = (cb * z + ca) * inv_kap; lg2 = log1p((tv * tv) * inv_dfm)
                logd_ptr[3 * t + 2] = lg2; q2 = -hdf * lg2
                if not (isfinite(q0) and isfinite(q1) and isfinite(q2)): return 0
                sc = q0
                if q1 > sc: sc = q1
                if q2 > sc: sc = q2
                d0 = isig0 if q0 == sc else isig0 * exp(q0 - sc)
                d1 = isig1 if q1 == sc else isig1 * exp(q1 - sc)
                d2 = isig2 if q2 == sc else isig2 * exp(q2 - sc)
                j0 = a0 * d0; j1 = a1 * d1; j2 = a2 * d2; c = j0 + j1 + j2
                if not (c > 0.0): return 0
                inv_c = 1.0 / c
                f0 = j0 * inv_c; f1 = j1 * inv_c; f2 = j2 * inv_c
                filt_ptr[3 * t] = f0; filt_ptr[3 * t + 1] = f1; filt_ptr[3 * t + 2] = f2
                dcr_ptr[3 * t] = d0 * inv_c; dcr_ptr[3 * t + 1] = d1 * inv_c; dcr_ptr[3 * t + 2] = d2 * inv_c
                sum_sc += sc; prod_c *= c
                if not (1e-80 < prod_c < 1e80): log_prod += log(prod_c); prod_c = 1.0
                a0 = f0 * p00 + f1 * p10 + f2 * p20
                a1 = f0 * p01 + f1 * p11 + f2 * p21
                a2 = f0 * p02 + f1 * p12 + f2 * p22
                e2_prev = e2
            for t in range(nobs - 1, -1, -1):
                lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
                r = y_ptr[t] - mu
                f0 = filt_ptr[3 * t]; f1 = filt_ptr[3 * t + 1]; f2 = filt_ptr[3 * t + 2]
                if t < nobs - 1:
                    bf0 = p00 * ba0 + p01 * ba1 + p02 * ba2
                    bf1 = p10 * ba0 + p11 * ba1 + p12 * ba2
                    bf2 = p20 * ba0 + p21 * ba1 + p22 * ba2
                    bt00 += f0 * ba0; bt01 += f0 * ba1; bt02 += f0 * ba2
                    bt10 += f1 * ba0; bt11 += f1 * ba1; bt12 += f1 * ba2
                    bt20 += f2 * ba0; bt21 += f2 * ba1; bt22 += f2 * ba2
                else:
                    bf0 = 0.0; bf1 = 0.0; bf2 = 0.0
                dot_fn = f0 * bf0 + f1 * bf1 + f2 * bf2
                bt0 = 1.0 + bf0 - dot_fn; bt1 = 1.0 + bf1 - dot_fn; bt2 = 1.0 + bf2 - dot_fn
                bld0 = f0 * bt0; bld1 = f1 * bt1; bld2 = f2 * bt2
                ba0 = dcr_ptr[3 * t] * bt0; ba1 = dcr_ptr[3 * t + 1] * bt1; ba2 = dcr_ptr[3 * t + 2] * bt2
                gr_t = 2.0 * r * next_ge2; cur_ge2 = 0.0
                # R0
                s0 = var_ptr[3 * t]; isig0 = isig_ptr[3 * t]; inv_s2 = isig0 * isig0
                z = r * isig0; w = z + aob
                if w > 0.0: sgn = 1.0; inv_kap = ikp
                elif w < 0.0: sgn = -1.0; inv_kap = ikn
                else: sgn = 0.0; inv_kap = 1.0
                tv = (cb * z + ca) * inv_kap; u = tv * tv; q_val = u * inv_dfm; inv_D = 1.0 / (1.0 + q_val)
                g_tv = -bld0 * 2.0 * hdf * tv * inv_D * inv_dfm; g_z = g_tv * cb * inv_kap
                gr_t += g_z * isig0; bs2 = -0.5 * (bld0 + g_z * z) * inv_s2
                bc0 += bld0; bhdf -= bld0 * logd_ptr[3 * t]; bdfm += bld0 * hdf * q_val * inv_D * inv_dfm
                bcb += g_tv * z * inv_kap; bca += g_tv * inv_kap; blam -= g_tv * tv * sgn * inv_kap
                gs2 = bs2 + fut0
                if s0 <= lb or s0 >= ub:
                    raw_v = om0 + al0 * (backcast if t == 0 else (y_ptr[t - 1] - mu) * (y_ptr[t - 1] - mu)) + be0 * (backcast if t == 0 else var_ptr[3 * (t - 1)])
                    if raw_v < lb or raw_v > DBL_MAX: gs2 = 0.0
                    elif raw_v > ub: gs2 *= ub / raw_v
                g00 += gs2
                if t == 0: g01 += gs2 * backcast; g02 += gs2 * backcast
                else:
                    r_lag = y_ptr[t - 1] - mu; g01 += gs2 * (r_lag * r_lag); cur_ge2 += gs2 * al0
                    g02 += gs2 * var_ptr[3 * (t - 1)]; fut0 = gs2 * be0
                # R1
                s1 = var_ptr[3 * t + 1]; isig1 = isig_ptr[3 * t + 1]; inv_s2 = isig1 * isig1
                z = r * isig1; w = z + aob
                if w > 0.0: sgn = 1.0; inv_kap = ikp
                elif w < 0.0: sgn = -1.0; inv_kap = ikn
                else: sgn = 0.0; inv_kap = 1.0
                tv = (cb * z + ca) * inv_kap; u = tv * tv; q_val = u * inv_dfm; inv_D = 1.0 / (1.0 + q_val)
                g_tv = -bld1 * 2.0 * hdf * tv * inv_D * inv_dfm; g_z = g_tv * cb * inv_kap
                gr_t += g_z * isig1; bs2 = -0.5 * (bld1 + g_z * z) * inv_s2
                bc0 += bld1; bhdf -= bld1 * logd_ptr[3 * t + 1]; bdfm += bld1 * hdf * q_val * inv_D * inv_dfm
                bcb += g_tv * z * inv_kap; bca += g_tv * inv_kap; blam -= g_tv * tv * sgn * inv_kap
                gs2 = bs2 + fut1
                if s1 <= lb or s1 >= ub:
                    raw_v = om1 + al1 * (backcast if t == 0 else (y_ptr[t - 1] - mu) * (y_ptr[t - 1] - mu)) + be1 * (backcast if t == 0 else var_ptr[3 * (t - 1) + 1])
                    if raw_v < lb or raw_v > DBL_MAX: gs2 = 0.0
                    elif raw_v > ub: gs2 *= ub / raw_v
                g10 += gs2
                if t == 0: g11_v += gs2 * backcast; g12 += gs2 * backcast
                else:
                    r_lag = y_ptr[t - 1] - mu; g11_v += gs2 * (r_lag * r_lag); cur_ge2 += gs2 * al1
                    g12 += gs2 * var_ptr[3 * (t - 1) + 1]; fut1 = gs2 * be1
                # R2
                s2 = var_ptr[3 * t + 2]; isig2 = isig_ptr[3 * t + 2]; inv_s2 = isig2 * isig2
                z = r * isig2; w = z + aob
                if w > 0.0: sgn = 1.0; inv_kap = ikp
                elif w < 0.0: sgn = -1.0; inv_kap = ikn
                else: sgn = 0.0; inv_kap = 1.0
                tv = (cb * z + ca) * inv_kap; u = tv * tv; q_val = u * inv_dfm; inv_D = 1.0 / (1.0 + q_val)
                g_tv = -bld2 * 2.0 * hdf * tv * inv_D * inv_dfm; g_z = g_tv * cb * inv_kap
                gr_t += g_z * isig2; bs2 = -0.5 * (bld2 + g_z * z) * inv_s2
                bc0 += bld2; bhdf -= bld2 * logd_ptr[3 * t + 2]; bdfm += bld2 * hdf * q_val * inv_D * inv_dfm
                bcb += g_tv * z * inv_kap; bca += g_tv * inv_kap; blam -= g_tv * tv * sgn * inv_kap
                gs2 = bs2 + fut2
                if s2 <= lb or s2 >= ub:
                    raw_v = om2 + al2 * (backcast if t == 0 else (y_ptr[t - 1] - mu) * (y_ptr[t - 1] - mu)) + be2 * (backcast if t == 0 else var_ptr[3 * (t - 1) + 2])
                    if raw_v < lb or raw_v > DBL_MAX: gs2 = 0.0
                    elif raw_v > ub: gs2 *= ub / raw_v
                g20 += gs2
                if t == 0: g21 += gs2 * backcast; g22 += gs2 * backcast
                else:
                    r_lag = y_ptr[t - 1] - mu; g21 += gs2 * (r_lag * r_lag); cur_ge2 += gs2 * al2
                    g22 += gs2 * var_ptr[3 * (t - 1) + 2]; fut2 = gs2 * be2
                next_ge2 = cur_ge2
                if gr_ptr != NULL: gr_ptr[t] = gr_t
                else: g_mu += gr_t
        gvp_ptr[0] = g00; gvp_ptr[1] = g01; gvp_ptr[2] = g02
        gvp_ptr[3] = g10; gvp_ptr[4] = g11_v; gvp_ptr[5] = g12
        gvp_ptr[6] = g20; gvp_ptr[7] = g21; gvp_ptr[8] = g22
        bar_trans_ptr[0] = bt00; bar_trans_ptr[1] = bt01; bar_trans_ptr[2] = bt02
        bar_trans_ptr[3] = bt10; bar_trans_ptr[4] = bt11; bar_trans_ptr[5] = bt12
        bar_trans_ptr[6] = bt20; bar_trans_ptr[7] = bt21; bar_trans_ptr[8] = bt22
        bar_pi_out[0] = ba0; bar_pi_out[1] = ba1; bar_pi_out[2] = ba2
        bar_c0_out[0] = bc0; bar_hdf_out[0] = bhdf; bar_dfm_out[0] = bdfm
        bar_ca_out[0] = bca; bar_cb_out[0] = bcb; bar_lam_out[0] = blam
        total_ll_out[0] = log_prod + log(prod_c) + sum_sc + <double>nobs * c0_d; grad_mu_out[0] = g_mu
        return 1
    return 0


def filter_loglik_grad_y(
    const double[::1] parameters,
    const double[::1] y,
    double mu,
    int resid_mode,
    int k,
    int p,
    int o,
    int q,
    double backcast,
    const double[:, ::1] var_bounds,
    int dist_id,
    const double[::1] dist_params,
    double[::1] work_buf=None,
    signed char[::1] c_pos_buf=None,
):
    """
    resid_mode == 1 (ConstantMean): r[t] = y[t] - mu, returns (total_ll, grad_vp, grad_dp, grad_mu_float).
    resid_mode == 0 (general): r[t] = y[t], returns (total_ll, grad_vp, grad_dp, grad_resids_array).
    """
    cdef Py_ssize_t nobs = y.shape[0]
    cdef int rsize = 1 + p + o + q
    cdef int kv = k * rsize + k * (k - 1)
    cdef int kd = <int>dist_params.shape[0]
    cdef np.ndarray[np.float64_t, ndim=1] grad_vp = np.zeros(kv, dtype=np.float64)
    cdef np.ndarray[np.float64_t, ndim=1] grad_dp = np.zeros(kd, dtype=np.float64)
    cdef np.ndarray[np.float64_t, ndim=1] grad_resids = None
    cdef double* gvp_ptr = <double*>grad_vp.data
    cdef double* gdp_ptr = <double*>grad_dp.data if kd > 0 else NULL
    cdef double* gr_ptr = NULL
    cdef const double* p_ptr = &parameters[0]
    cdef const double* y_ptr = &y[0] if nobs > 0 else NULL
    cdef const double* vb_ptr = &var_bounds[0, 0] if nobs > 0 else NULL
    cdef DistPrecomp dc
    cdef double trans_local[32 * 32]
    cdef np.ndarray[np.float64_t, ndim=2] trans_arr = np.empty((k, k), dtype=np.float64) if k > 32 else None
    cdef double* trans_ptr = <double*>trans_arr.data if k > 32 else trans_local
    cdef np.ndarray[np.float64_t, ndim=1] init_arr
    cdef bint g11 = (p == 1 and o == 0 and q == 1)
    cdef Py_ssize_t n_blocks
    cdef double* work_mem = NULL
    cdef bint own_work = False
    cdef bint own_cpos = False
    cdef double* var_ptr = NULL
    cdef double* filt_ptr = NULL
    cdef double* dc_ratio_ptr = NULL
    cdef double* isig_ptr = NULL
    cdef double* logd_ptr = NULL
    cdef double* fut_s2_ptr = NULL
    cdef signed char* c_pos_ptr = NULL
    cdef double prob_stack[32]
    cdef double bar_a_stack[32]
    cdef double bar_f_stack[32]
    cdef double ld_stack[32]
    cdef double fut_stack[32]
    cdef double bar_trans_stack[32 * 32]
    cdef double* prob_ptr = prob_stack
    cdef double* bar_a_ptr = bar_a_stack
    cdef double* bar_f_ptr = bar_f_stack
    cdef double* ld_ptr = ld_stack
    cdef double* bar_trans_ptr = bar_trans_stack
    cdef Py_ssize_t t, tau
    cdef int j, i, a, b, loc
    cdef double total_ll = 0.0, grad_mu_neg = 0.0, gr_t, next_ge2 = 0.0, cur_ge2
    cdef double lb, ub, r, e2, val, raw_val, r_lag, d_cl, g_s2
    cdef double sc, d_j, v, c, dot_fn, beta_j, bar_ld, bar_s2
    cdef double inv_s2, sig, inv_sig, z, w, sgn, kap, inv_kap, tv, u, q_val, D_val, inv_D, g_tv, g_z, y_ged, w_pow, lgd
    cdef double bar_c0 = 0.0, bar_half_dfp1 = 0.0, bar_dfm2 = 0.0
    cdef double bar_const_a = 0.0, bar_const_b = 0.0, bar_lam_eff = 0.0
    cdef double bar_ged_nu = 0.0, bar_ged_c = 0.0
    cdef bint is_fin, use_fast_q, row_fast

    if resid_mode == 0 or not g11:
        grad_resids = np.zeros(nobs, dtype=np.float64)
        if nobs > 0:
            gr_ptr = <double*>grad_resids.data

    if nobs == 0:
        if resid_mode == 1:
            return 0.0, grad_vp, grad_dp, 0.0
        return 0.0, grad_vp, grad_dp, grad_resids

    init_dist_precomp(&dc, dist_id, &dist_params[0] if kd > 0 else NULL)
    use_fast_q = dc.valid_fast and (dist_id == 0 or dist_id == 1 or dist_id == 2)
    fill_transition(&p_ptr[k * rsize], k, trans_ptr)

    if k > 32:
        prob_ptr = <double*>malloc((4 * k + k * k) * sizeof(double))
        bar_a_ptr = prob_ptr + k
        bar_f_ptr = prob_ptr + 2 * k
        ld_ptr = prob_ptr + 3 * k
        bar_trans_ptr = prob_ptr + 4 * k

    n_blocks = 4 + (1 if (dist_id == 1 or dist_id == 2) else 0) + (0 if g11 else 1)
    if work_buf is not None and work_buf.shape[0] >= n_blocks * nobs * k:
        work_mem = &work_buf[0]
    else:
        work_mem = <double*>malloc(n_blocks * nobs * k * sizeof(double))
        own_work = True
    if c_pos_buf is not None and c_pos_buf.shape[0] >= nobs:
        c_pos_ptr = &c_pos_buf[0]
    else:
        c_pos_ptr = <signed char*>malloc(nobs * sizeof(signed char))
        own_cpos = True
    if work_mem == NULL or c_pos_ptr == NULL:
        if own_work and work_mem != NULL: free(work_mem)
        if own_cpos and c_pos_ptr != NULL: free(c_pos_ptr)
        if k > 32: free(prob_ptr)
        raise MemoryError()

    var_ptr = work_mem
    filt_ptr = work_mem + nobs * k
    dc_ratio_ptr = work_mem + 2 * nobs * k
    isig_ptr = work_mem + 3 * nobs * k
    if dist_id == 1 or dist_id == 2:
        logd_ptr = work_mem + 4 * nobs * k
        if not g11:
            fut_s2_ptr = work_mem + 5 * nobs * k
    else:
        if not g11:
            fut_s2_ptr = work_mem + 4 * nobs * k

    try:
        if k > 32 or not _stationary_fast(trans_ptr, k, prob_ptr):
            if trans_arr is None:
                trans_arr = np.empty((k, k), dtype=np.float64)
                for j in range(k * k): (<double*>trans_arr.data)[j] = trans_ptr[j]
            init_arr = _lstsq_stationary(trans_arr)
            for j in range(k):
                prob_ptr[j] = init_arr[j]

        if g11:
            for j in range(k):
                fut_stack[j] = 0.0
        else:
            for t in range(nobs * k):
                fut_s2_ptr[t] = 0.0
        for j in range(k * k):
            bar_trans_ptr[j] = 0.0
        for j in range(k):
            bar_a_ptr[j] = 0.0

        if g11 and (k == 2 or k == 3) and (dist_id == 0 or dist_id == 2):
            if _fast_grad_g11(
                p_ptr, y_ptr, mu, nobs, k, backcast, vb_ptr, &dc, trans_ptr, prob_ptr,
                work_mem, gvp_ptr, bar_trans_ptr, bar_a_ptr,
                &bar_c0, &bar_half_dfp1, &bar_dfm2, &bar_const_a, &bar_const_b, &bar_lam_eff,
                &total_ll, &grad_mu_neg, gr_ptr
            ):
                _grad_free_from_adjoints(&p_ptr[k * rsize], k, bar_trans_ptr, bar_a_ptr, &gvp_ptr[k * rsize])
                if kd > 0:
                    _grad_dp_from_adjoints(
                        dist_id, dist_params,
                        bar_c0, bar_half_dfp1, bar_dfm2, bar_const_a, bar_const_b, bar_lam_eff, 0.0, 0.0,
                        gdp_ptr,
                    )
                if resid_mode == 1:
                    return total_ll, grad_vp, grad_dp, grad_mu_neg
                return total_ll, grad_vp, grad_dp, grad_resids
            # Reset partial outputs if fallback triggered mid-series
            for j in range(kv): gvp_ptr[j] = 0.0
            if gr_ptr != NULL:
                for t in range(nobs): gr_ptr[t] = 0.0

        # 1. Forward pass
        r_lag = backcast
        for t in range(nobs):
            lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
            r = y_ptr[t] - mu
            e2 = r * r
            row_fast = use_fast_q and isfinite(e2)
            if g11:
                for j in range(k):
                    loc = j * 3
                    val = p_ptr[loc] + p_ptr[loc + 1] * r_lag + p_ptr[loc + 2] * (backcast if t == 0 else var_ptr[(t - 1) * k + j])
                    val = clamp_var(val, lb, ub)
                    var_ptr[t * k + j] = val
                    if not (1e-30 < val < 1e30):
                        row_fast = False
                r_lag = e2
            else:
                for j in range(k):
                    loc = j * rsize
                    val = p_ptr[loc]; loc += 1
                    for i in range(p):
                        if t - 1 - i < 0: val += p_ptr[loc] * backcast
                        else: raw_val = y_ptr[t - 1 - i] - mu; val += p_ptr[loc] * (raw_val * raw_val)
                        loc += 1
                    for i in range(o):
                        if t - 1 - i < 0: val += p_ptr[loc] * 0.5 * backcast
                        else:
                            raw_val = y_ptr[t - 1 - i] - mu
                            if raw_val < 0.0: val += p_ptr[loc] * (raw_val * raw_val)
                        loc += 1
                    for i in range(q):
                        if t - 1 - i < 0: val += p_ptr[loc] * backcast
                        else: val += p_ptr[loc] * var_ptr[(t - 1 - i) * k + j]
                        loc += 1
                    val = clamp_var(val, lb, ub)
                    var_ptr[t * k + j] = val
                    if not (1e-30 < val < 1e30):
                        row_fast = False

            if row_fast and k > 1:
                for j in range(k):
                    val = var_ptr[t * k + j]
                    inv_sig = 1.0 / sqrt(val)
                    isig_ptr[t * k + j] = inv_sig
                    if dist_id == 0:
                        ld_ptr[j] = -0.5 * e2 * (inv_sig * inv_sig)
                    elif dist_id == 1:
                        lgd = log1p(e2 * (inv_sig * inv_sig) * dc.inv_dfm2)
                        logd_ptr[t * k + j] = lgd
                        ld_ptr[j] = -dc.half_dfp1 * lgd
                    else:
                        z = r * inv_sig
                        w = z + dc.a_over_b
                        inv_kap = dc.inv_kap_pos if w > 0.0 else (dc.inv_kap_neg if w < 0.0 else 1.0)
                        tv = (dc.const_b * z + dc.const_a) * inv_kap
                        lgd = log1p((tv * tv) * dc.inv_dfm2)
                        logd_ptr[t * k + j] = lgd
                        ld_ptr[j] = -dc.half_dfp1 * lgd
                sc = ld_ptr[0]
                for j in range(1, k):
                    if ld_ptr[j] > sc:
                        sc = ld_ptr[j]
                c = 0.0
                for j in range(k):
                    inv_sig = isig_ptr[t * k + j]
                    d_j = inv_sig if ld_ptr[j] == sc else inv_sig * exp(ld_ptr[j] - sc)
                    dc_ratio_ptr[t * k + j] = d_j
                    v = prob_ptr[j] * d_j
                    filt_ptr[t * k + j] = v
                    c += v
                if c > 0.0:
                    for j in range(k):
                        filt_ptr[t * k + j] /= c
                        dc_ratio_ptr[t * k + j] /= c
                    c_pos_ptr[t] = 1
                else:
                    for j in range(k):
                        filt_ptr[t * k + j] = prob_ptr[j]
                        dc_ratio_ptr[t * k + j] = 0.0
                    c = DBL_MIN
                    c_pos_ptr[t] = 0
                total_ll += log(c) + sc + dc.c0
                if t < nobs - 1:
                    if k == 2:
                        v = filt_ptr[2 * t] * trans_ptr[0] + filt_ptr[2 * t + 1] * trans_ptr[2]
                        prob_ptr[1] = filt_ptr[2 * t] * trans_ptr[1] + filt_ptr[2 * t + 1] * trans_ptr[3]
                        prob_ptr[0] = v
                    elif k == 3:
                        v = filt_ptr[3 * t] * trans_ptr[0] + filt_ptr[3 * t + 1] * trans_ptr[3] + filt_ptr[3 * t + 2] * trans_ptr[6]
                        raw_val = filt_ptr[3 * t] * trans_ptr[1] + filt_ptr[3 * t + 1] * trans_ptr[4] + filt_ptr[3 * t + 2] * trans_ptr[7]
                        prob_ptr[2] = filt_ptr[3 * t] * trans_ptr[2] + filt_ptr[3 * t + 1] * trans_ptr[5] + filt_ptr[3 * t + 2] * trans_ptr[8]
                        prob_ptr[0] = v; prob_ptr[1] = raw_val
                    else:
                        for b in range(k):
                            v = 0.0
                            for a in range(k):
                                v += filt_ptr[t * k + a] * trans_ptr[a * k + b]
                            prob_ptr[b] = v
                continue

            for j in range(k):
                val = var_ptr[t * k + j]
                inv_sig = 1.0 / sqrt(val)
                isig_ptr[t * k + j] = inv_sig
                ld_ptr[j] = eval_log_dens(&dc, r, e2, val)
                if dist_id == 1:
                    logd_ptr[t * k + j] = log(1.0 + e2 / (val * dc.dfm2))
                elif dist_id == 2:
                    z = r * inv_sig
                    w = z + dc.a_over_b
                    sgn = 1.0 if w > 0.0 else (-1.0 if w < 0.0 else 0.0)
                    tv = (dc.const_b * z + dc.const_a) / (1.0 + sgn * dc.lam_eff)
                    logd_ptr[t * k + j] = log(1.0 + (tv * tv) / dc.dfm2)

            if k == 1:
                is_fin = isfinite(ld_ptr[0])
                c_pos_ptr[t] = 1 if is_fin else 0
                filt_ptr[t] = 1.0
                dc_ratio_ptr[t] = 0.0
                total_ll += ld_ptr[0] if is_fin else -INFINITY
            else:
                sc = ld_ptr[0]
                for j in range(1, k):
                    v = ld_ptr[j]
                    if isnan(v): sc = NAN; break
                    elif v > sc: sc = v
                is_fin = isfinite(sc)
                if not is_fin: sc = 0.0
                c = 0.0
                for j in range(k):
                    d_j = exp(ld_ptr[j] - sc)
                    if not isfinite(d_j): d_j = 0.0
                    dc_ratio_ptr[t * k + j] = d_j
                    v = prob_ptr[j] * d_j
                    filt_ptr[t * k + j] = v
                    c += v
                if c > 0.0:
                    for j in range(k):
                        filt_ptr[t * k + j] /= c
                        dc_ratio_ptr[t * k + j] /= c
                    c_pos_ptr[t] = 1 if is_fin else 2
                else:
                    for j in range(k):
                        filt_ptr[t * k + j] = prob_ptr[j]
                        dc_ratio_ptr[t * k + j] = 0.0
                    c = DBL_MIN; c_pos_ptr[t] = 0
                total_ll += (log(c) + sc) if is_fin else -INFINITY
                if t < nobs - 1:
                    for b in range(k):
                        v = 0.0
                        for a in range(k):
                            v += filt_ptr[t * k + a] * trans_ptr[a * k + b]
                        prob_ptr[b] = v

        if not isfinite(total_ll):
            if resid_mode == 1:
                return total_ll, grad_vp, grad_dp, 0.0
            return total_ll, grad_vp, grad_dp, grad_resids

        # 2. Backward adjoint pass
        for t in range(nobs - 1, -1, -1):
            lb = vb_ptr[2 * t]; ub = vb_ptr[2 * t + 1]
            r = y_ptr[t] - mu
            e2 = r * r

            if k == 1:
                ld_ptr[0] = 1.0 if c_pos_ptr[t] == 1 else 0.0
            else:
                if t < nobs - 1:
                    if k == 2:
                        bar_f_ptr[0] = trans_ptr[0] * bar_a_ptr[0] + trans_ptr[1] * bar_a_ptr[1]
                        bar_f_ptr[1] = trans_ptr[2] * bar_a_ptr[0] + trans_ptr[3] * bar_a_ptr[1]
                        bar_trans_ptr[0] += filt_ptr[2 * t] * bar_a_ptr[0]
                        bar_trans_ptr[1] += filt_ptr[2 * t] * bar_a_ptr[1]
                        bar_trans_ptr[2] += filt_ptr[2 * t + 1] * bar_a_ptr[0]
                        bar_trans_ptr[3] += filt_ptr[2 * t + 1] * bar_a_ptr[1]
                    elif k == 3:
                        bar_f_ptr[0] = trans_ptr[0] * bar_a_ptr[0] + trans_ptr[1] * bar_a_ptr[1] + trans_ptr[2] * bar_a_ptr[2]
                        bar_f_ptr[1] = trans_ptr[3] * bar_a_ptr[0] + trans_ptr[4] * bar_a_ptr[1] + trans_ptr[5] * bar_a_ptr[2]
                        bar_f_ptr[2] = trans_ptr[6] * bar_a_ptr[0] + trans_ptr[7] * bar_a_ptr[1] + trans_ptr[8] * bar_a_ptr[2]
                        for a in range(3):
                            v = filt_ptr[3 * t + a]
                            bar_trans_ptr[3 * a] += v * bar_a_ptr[0]
                            bar_trans_ptr[3 * a + 1] += v * bar_a_ptr[1]
                            bar_trans_ptr[3 * a + 2] += v * bar_a_ptr[2]
                    else:
                        for a in range(k):
                            v = 0.0
                            for b in range(k):
                                v += trans_ptr[a * k + b] * bar_a_ptr[b]
                                bar_trans_ptr[a * k + b] += filt_ptr[t * k + a] * bar_a_ptr[b]
                            bar_f_ptr[a] = v
                else:
                    for a in range(k):
                        bar_f_ptr[a] = 0.0

                if c_pos_ptr[t] == 1:
                    dot_fn = 0.0
                    for j in range(k):
                        dot_fn += filt_ptr[t * k + j] * bar_f_ptr[j]
                    for j in range(k):
                        beta_j = 1.0 + bar_f_ptr[j] - dot_fn
                        ld_ptr[j] = filt_ptr[t * k + j] * beta_j
                        bar_a_ptr[j] = dc_ratio_ptr[t * k + j] * beta_j
                else:
                    for j in range(k):
                        ld_ptr[j] = 0.0
                        bar_a_ptr[j] = bar_f_ptr[j]

            gr_t = 2.0 * r * next_ge2 if g11 else gr_ptr[t]
            cur_ge2 = 0.0

            for j in range(k):
                bar_ld = ld_ptr[j]
                val = var_ptr[t * k + j]
                inv_sig = isig_ptr[t * k + j]
                inv_s2 = inv_sig * inv_sig
                if dist_id == 0:
                    bar_s2 = bar_ld * 0.5 * (e2 * inv_s2 - 1.0) * inv_s2
                    gr_t += -bar_ld * r * inv_s2
                elif dist_id == 1:
                    q_val = e2 * inv_s2 * dc.inv_dfm2
                    inv_D = 1.0 / (1.0 + q_val)
                    bar_s2 = bar_ld * (dc.half_dfp1 * q_val * inv_D - 0.5) * inv_s2
                    gr_t += -bar_ld * 2.0 * dc.half_dfp1 * r * inv_s2 * inv_D * dc.inv_dfm2
                    bar_c0 += bar_ld
                    bar_half_dfp1 += -bar_ld * logd_ptr[t * k + j]
                    bar_dfm2 += bar_ld * dc.half_dfp1 * q_val * inv_D * dc.inv_dfm2
                elif dist_id == 2:
                    z = r * inv_sig
                    w = z + dc.a_over_b
                    if w > 0.0:
                        sgn = 1.0; inv_kap = dc.inv_kap_pos
                    elif w < 0.0:
                        sgn = -1.0; inv_kap = dc.inv_kap_neg
                    else:
                        sgn = 0.0; inv_kap = 1.0
                    tv = (dc.const_b * z + dc.const_a) * inv_kap
                    u = tv * tv
                    q_val = u * dc.inv_dfm2
                    inv_D = 1.0 / (1.0 + q_val)
                    g_tv = -bar_ld * 2.0 * dc.half_dfp1 * tv * inv_D * dc.inv_dfm2
                    g_z = g_tv * dc.const_b * inv_kap
                    gr_t += g_z * inv_sig
                    bar_s2 = -0.5 * (bar_ld + g_z * z) * inv_s2
                    bar_c0 += bar_ld
                    bar_half_dfp1 += -bar_ld * logd_ptr[t * k + j]
                    bar_dfm2 += bar_ld * dc.half_dfp1 * q_val * inv_D * dc.inv_dfm2
                    bar_const_b += g_tv * z * inv_kap
                    bar_const_a += g_tv * inv_kap
                    bar_lam_eff += -g_tv * tv * sgn * inv_kap
                else:
                    y_ged = fabs(r) * inv_sig / dc.ged_c
                    w_pow = pow(y_ged, dc.ged_nu)
                    bar_s2 = bar_ld * (0.25 * dc.ged_nu * w_pow - 0.5) * inv_s2
                    if r != 0.0:
                        gr_t += -bar_ld * 0.5 * dc.ged_nu * w_pow / r
                    bar_c0 += bar_ld
                    if y_ged > 0.0:
                        bar_ged_nu += -bar_ld * 0.5 * w_pow * log(y_ged)
                    bar_ged_c += bar_ld * 0.5 * dc.ged_nu * w_pow / dc.ged_c

                g_s2 = bar_s2 + (fut_stack[j] if g11 else fut_s2_ptr[t * k + j])
                if val <= lb or val >= ub:
                    loc = j * rsize
                    raw_val = p_ptr[loc]; loc += 1
                    for i in range(p):
                        if t - 1 - i < 0: raw_val += p_ptr[loc] * backcast
                        else: r_lag = y_ptr[t - 1 - i] - mu; raw_val += p_ptr[loc] * (r_lag * r_lag)
                        loc += 1
                    for i in range(o):
                        if t - 1 - i < 0: raw_val += p_ptr[loc] * 0.5 * backcast
                        else:
                            r_lag = y_ptr[t - 1 - i] - mu
                            if r_lag < 0.0: raw_val += p_ptr[loc] * (r_lag * r_lag)
                        loc += 1
                    for i in range(q):
                        if t - 1 - i < 0: raw_val += p_ptr[loc] * backcast
                        else: raw_val += p_ptr[loc] * var_ptr[(t - 1 - i) * k + j]
                        loc += 1
                    if raw_val < lb or raw_val > DBL_MAX: d_cl = 0.0
                    elif raw_val > ub: d_cl = ub / raw_val
                    else: d_cl = 1.0
                    g_s2 *= d_cl

                if g11:
                    loc = j * 3
                    gvp_ptr[loc] += g_s2
                    if t == 0:
                        gvp_ptr[loc + 1] += g_s2 * backcast
                        gvp_ptr[loc + 2] += g_s2 * backcast
                    else:
                        r_lag = y_ptr[t - 1] - mu
                        gvp_ptr[loc + 1] += g_s2 * (r_lag * r_lag)
                        cur_ge2 += g_s2 * p_ptr[loc + 1]
                        gvp_ptr[loc + 2] += g_s2 * var_ptr[(t - 1) * k + j]
                        fut_stack[j] = g_s2 * p_ptr[loc + 2]
                else:
                    loc = j * rsize
                    gvp_ptr[loc] += g_s2; loc += 1
                    for i in range(p):
                        tau = t - 1 - i
                        if tau < 0: gvp_ptr[loc] += g_s2 * backcast
                        else:
                            r_lag = y_ptr[tau] - mu
                            gvp_ptr[loc] += g_s2 * (r_lag * r_lag)
                            gr_ptr[tau] += g_s2 * p_ptr[loc] * 2.0 * r_lag
                        loc += 1
                    for i in range(o):
                        tau = t - 1 - i
                        if tau < 0: gvp_ptr[loc] += g_s2 * 0.5 * backcast
                        else:
                            r_lag = y_ptr[tau] - mu
                            if r_lag < 0.0:
                                gvp_ptr[loc] += g_s2 * (r_lag * r_lag)
                                gr_ptr[tau] += g_s2 * p_ptr[loc] * 2.0 * r_lag
                        loc += 1
                    for i in range(q):
                        tau = t - 1 - i
                        if tau < 0: gvp_ptr[loc] += g_s2 * backcast
                        else:
                            gvp_ptr[loc] += g_s2 * var_ptr[tau * k + j]
                            fut_s2_ptr[tau * k + j] += g_s2 * p_ptr[loc]
                        loc += 1

            if g11:
                next_ge2 = cur_ge2
                if resid_mode == 1:
                    grad_mu_neg += gr_t
                else:
                    gr_ptr[t] = gr_t
            else:
                gr_ptr[t] = gr_t

        if not g11 and resid_mode == 1:
            for t in range(nobs):
                grad_mu_neg += gr_ptr[t]

        if k > 1:
            _grad_free_from_adjoints(&p_ptr[k * rsize], k, bar_trans_ptr, bar_a_ptr, &gvp_ptr[k * rsize])

        if kd > 0:
            _grad_dp_from_adjoints(
                dist_id, dist_params,
                bar_c0, bar_half_dfp1, bar_dfm2, bar_const_a, bar_const_b, bar_lam_eff, bar_ged_nu, bar_ged_c,
                gdp_ptr,
            )
    finally:
        if own_work: free(work_mem)
        if own_cpos: free(c_pos_ptr)
        if k > 32:
            free(prob_ptr)

    if resid_mode == 1:
        # Return d(-total_ll)/d(mu) = +sum_t d(total_ll)/d(r_t)
        return total_ll, grad_vp, grad_dp, grad_mu_neg
    return total_ll, grad_vp, grad_dp, grad_resids


def filter_loglik_grad(
    const double[::1] parameters,
    const double[::1] resids,
    int k,
    int p,
    int o,
    int q,
    double backcast,
    const double[:, ::1] var_bounds,
    int dist_id,
    const double[::1] dist_params,
):
    return filter_loglik_grad_y(
        parameters, resids, 0.0, 0, k, p, o, q, backcast, var_bounds, dist_id, dist_params
    )


def msgarch_starting_values(
    const double[::1] resids,
    int k,
    int p,
    int o,
    int q,
    double backcast,
    const double[:, ::1] var_bounds,
):
    cdef Py_ssize_t nobs = resids.shape[0]
    cdef int rsize = 1 + p + o + q
    cdef const double* r_ptr = &resids[0] if nobs > 0 else NULL
    cdef const double* vb_ptr = &var_bounds[0, 0] if nobs > 0 else NULL
    cdef double grid[4]
    cdef double abg_grid[4]
    cdef int n_al = 4 if p > 0 else 1
    cdef int n_ga = 4 if o > 0 else 1
    cdef int ia, ig, ib, j, i, loc
    cdef Py_ssize_t t
    cdef double target = 0.0, r, e2, e2_prev, lb, ub, alpha, gamma, agb, om_c, al_c, ga_c, be_c, s2, ll, best_ll
    cdef np.ndarray[np.float64_t, ndim=1] garch_sv = np.empty(rsize, dtype=np.float64)
    cdef np.ndarray[np.float64_t, ndim=1] cand_sv = np.empty(rsize, dtype=np.float64)
    cdef double* sv_ptr = <double*>cand_sv.data
    cdef double* best_g_ptr = <double*>garch_sv.data
    cdef double* s2_hist = NULL
    cdef bint first_cand = True
    cdef double lows[3]
    cdef double highs[3]
    cdef double stays[3]
    cdef int kv = k * rsize + k * (k - 1)
    cdef np.ndarray[np.float64_t, ndim=1] ms_cand = np.empty(kv, dtype=np.float64)
    cdef np.ndarray[np.float64_t, ndim=1] ms_best = np.empty(kv, dtype=np.float64)
    cdef np.ndarray[np.float64_t, ndim=1] empty_dp = np.empty(0, dtype=np.float64)
    cdef double* mc_ptr = <double*>ms_cand.data
    cdef double ratio, sc_j, stay, off_d

    grid[0] = 0.01; grid[1] = 0.05; grid[2] = 0.1; grid[3] = 0.2
    abg_grid[0] = 0.5; abg_grid[1] = 0.7; abg_grid[2] = 0.9; abg_grid[3] = 0.98

    if nobs > 0:
        for t in range(nobs):
            r = r_ptr[t]
            target += r * r
        target /= <double>nobs
    if target == 0.0 or not isfinite(target):
        target = NAN

    if not (p == 1 and o == 0 and q == 1) and nobs > 0:
        s2_hist = <double*>malloc(nobs * sizeof(double))

    best_ll = -INFINITY
    try:
        for ia in range(n_al):
            alpha = grid[ia]
            for ig in range(n_ga):
                gamma = grid[ig]
                for ib in range(4):
                    agb = abg_grid[ib]
                    om_c = (1.0 - agb) * target
                    for j in range(rsize):
                        sv_ptr[j] = om_c
                    if p > 0:
                        al_c = alpha / <double>p
                        for j in range(1, 1 + p):
                            sv_ptr[j] = al_c
                        agb -= alpha
                    if o > 0:
                        ga_c = gamma / <double>o
                        for j in range(1 + p, 1 + p + o):
                            sv_ptr[j] = ga_c
                        agb -= 0.5 * gamma
                    if q > 0:
                        be_c = agb / <double>q
                        for j in range(1 + p + o, rsize):
                            sv_ptr[j] = be_c

                    ll = 0.0
                    if p == 1 and o == 0 and q == 1:
                        s2 = backcast
                        e2_prev = backcast
                        al_c = sv_ptr[1]
                        be_c = sv_ptr[2]
                        for t in range(nobs):
                            s2 = clamp_var(om_c + al_c * e2_prev + be_c * s2, vb_ptr[2 * t], vb_ptr[2 * t + 1])
                            r = r_ptr[t]
                            e2 = r * r
                            ll += -0.5 * (LOG_2PI + log(s2) + e2 / s2)
                            e2_prev = e2
                    else:
                        for t in range(nobs):
                            s2 = sv_ptr[0]
                            loc = 1
                            for i in range(p):
                                if t - 1 - i < 0: s2 += sv_ptr[loc] * backcast
                                else: r = r_ptr[t - 1 - i]; s2 += sv_ptr[loc] * (r * r)
                                loc += 1
                            for i in range(o):
                                if t - 1 - i < 0: s2 += sv_ptr[loc] * 0.5 * backcast
                                else:
                                    r = r_ptr[t - 1 - i]
                                    if r < 0.0: s2 += sv_ptr[loc] * (r * r)
                                loc += 1
                            for i in range(q):
                                if t - 1 - i < 0: s2 += sv_ptr[loc] * backcast
                                else: s2 += sv_ptr[loc] * s2_hist[t - 1 - i]
                                loc += 1
                            s2 = clamp_var(s2, vb_ptr[2 * t], vb_ptr[2 * t + 1])
                            s2_hist[t] = s2
                            r = r_ptr[t]
                            ll += -0.5 * (LOG_2PI + log(s2) + (r * r) / s2)

                    if first_cand or (isnan(ll) and not isnan(best_ll)):
                        # Note: np.argmax treats NaN as winning first! Handle NaN identically if target is NaN:
                        if first_cand:
                            best_ll = ll
                            for j in range(rsize): best_g_ptr[j] = sv_ptr[j]
                            first_cand = False
                        elif isnan(ll):
                            best_ll = ll
                            for j in range(rsize): best_g_ptr[j] = sv_ptr[j]
                    elif not isnan(best_ll) and ll > best_ll:
                        best_ll = ll
                        for j in range(rsize): best_g_ptr[j] = sv_ptr[j]
    finally:
        if s2_hist != NULL:
            free(s2_hist)

    if k == 1:
        return garch_sv

    lows[0] = 0.5; highs[0] = 2.0
    lows[1] = 0.25; highs[1] = 4.0
    lows[2] = 0.1; highs[2] = 5.0
    stays[0] = 0.9; stays[1] = 0.97; stays[2] = 0.995

    best_ll = -INFINITY
    first_cand = True
    for ia in range(3):
        ratio = highs[ia] / lows[ia]
        for ib in range(3):
            stay = stays[ib]
            off_d = (1.0 - stay) / <double>(k - 1)
            for j in range(k):
                sc_j = lows[ia] * pow(ratio, <double>j / <double>(k - 1))
                mc_ptr[j * rsize] = best_g_ptr[0] * sc_j
                for i in range(1, rsize):
                    mc_ptr[j * rsize + i] = best_g_ptr[i]
            for j in range(k):
                for i in range(k - 1):
                    mc_ptr[k * rsize + j * (k - 1) + i] = stay if j == i else off_d
            ll = filter_loglik_scalar_y(ms_cand, resids, 0.0, k, p, o, q, backcast, var_bounds, 0, empty_dp)
            if not isfinite(ll):
                ll = -INFINITY
            if first_cand or ll > best_ll:
                best_ll = ll
                for j in range(kv):
                    (<double*>ms_best.data)[j] = mc_ptr[j]
                first_cand = False
    return ms_best


def simulate_core(
    const double[:, ::1] regimes,
    const double[:, ::1] trans,
    const double[::1] initial_pi,
    const double[::1] errors,
    const double[::1] uniforms,
    const double[::1] start_var,
    int p,
    int o,
    int q,
):
    cdef Py_ssize_t total = errors.shape[0]
    cdef int k = <int>regimes.shape[0]
    cdef int rsize = 1 + p + o + q
    cdef int max_lag = p
    cdef np.ndarray[np.float64_t, ndim=1] data = np.zeros(total, dtype=np.float64)
    cdef np.ndarray[np.float64_t, ndim=1] selected = np.zeros(total, dtype=np.float64)
    cdef np.ndarray[np.int64_t, ndim=1] path = np.zeros(total, dtype=np.int64)
    cdef np.ndarray[np.float64_t, ndim=2] sigma2 = np.zeros((total, k), dtype=np.float64)
    cdef double* data_ptr = <double*>data.data
    cdef double* sel_ptr = <double*>selected.data
    cdef np.int64_t* path_ptr = <np.int64_t*>path.data
    cdef double* sig_ptr = <double*>sigma2.data
    cdef const double* reg_ptr = &regimes[0, 0]
    cdef double init_cum[32]
    cdef double cum_tr[32 * 32]
    cdef double* ic_ptr = init_cum
    cdef double* ct_ptr = cum_tr
    cdef Py_ssize_t t, limit
    cdef int j, i, state = 0
    cdef double acc, u, val, shock

    if o > max_lag: max_lag = o
    if q > max_lag: max_lag = q
    if total == 0:
        return data, selected, path

    if k > 1:
        if k > 32:
            ic_ptr = <double*>malloc((k + k * k) * sizeof(double))
            ct_ptr = ic_ptr + k
        try:
            acc = 0.0
            for j in range(k):
                acc += initial_pi[j]
                ic_ptr[j] = acc
            for i in range(k):
                acc = 0.0
                for j in range(k):
                    acc += trans[i, j]
                    ct_ptr[i * k + j] = acc
            u = uniforms[0]
            state = 0
            while state < k - 1 and ic_ptr[state] <= u:
                state += 1
            path_ptr[0] = state
            for t in range(1, total):
                u = uniforms[t]
                j = 0
                while j < k - 1 and ct_ptr[state * k + j] <= u:
                    j += 1
                state = j
                path_ptr[t] = state
        finally:
            if k > 32:
                free(ic_ptr)

    limit = max_lag if max_lag < total else total
    for t in range(limit):
        for j in range(k):
            sig_ptr[t * k + j] = start_var[j]
        state = <int>path_ptr[t]
        val = sig_ptr[t * k + state]
        sel_ptr[t] = val
        data_ptr[t] = errors[t] * sqrt(val)

    for t in range(max_lag, total):
        for j in range(k):
            val = reg_ptr[j * rsize]
            for i in range(p):
                shock = data_ptr[t - 1 - i]
                val += reg_ptr[j * rsize + 1 + i] * (shock * shock)
            for i in range(o):
                shock = data_ptr[t - 1 - i]
                if shock < 0.0:
                    val += reg_ptr[j * rsize + 1 + p + i] * (shock * shock)
            for i in range(q):
                val += reg_ptr[j * rsize + 1 + p + o + i] * sig_ptr[(t - 1 - i) * k + j]
            sig_ptr[t * k + j] = val
        state = <int>path_ptr[t]
        val = sig_ptr[t * k + state]
        sel_ptr[t] = val
        data_ptr[t] = errors[t] * sqrt(val)

    return data, selected, path
