#!python
"""
Compiled kernels of the Markov-switching GARCH process.

The kernels compute, in one pass over the sample, the variance recursion of every
regime, the density of the observation in every regime, the Hamilton filter and,
optionally, the Kim smoother. A second kernel returns the gradient of the
log-likelihood by a reverse sweep of the same recursions.
"""

import numpy as np

from libc.float cimport DBL_MAX
from libc.math cimport INFINITY, exp, fabs, isfinite, isnan, lgamma, log, sqrt
from libc.stdlib cimport free, malloc

cdef double LOG2PI = 1.8378770664093454835606594728112  # log(2 pi)
cdef double TINY = 2.2250738585072014e-308
# The unscaled densities are used while their weighted sum is in this range
cdef double FAST_LOW = 1e-250
cdef double FAST_HIGH = 1e250


cdef inline double _clip01(double v) noexcept nogil:
    if v < 0.0:
        return 0.0
    if v > 1.0:
        return 1.0
    return v


cdef void _transition(const double* free_p, int k, double* trans) noexcept nogil:
    """Row stochastic matrix from the free entries, clipped as in the Python code"""
    cdef int a, b
    cdef double s, v, total
    cdef bint renorm = False
    for a in range(k):
        s = 0.0
        for b in range(k - 1):
            v = _clip01(free_p[a * (k - 1) + b])
            trans[a * k + b] = v
            s += v
        v = 1.0 - s
        if v < 0.0:
            v = 0.0
        trans[a * k + k - 1] = v
        total = 0.0
        for b in range(k):
            total += trans[a * k + b]
        if total != 1.0:
            renorm = True
    if renorm:
        for a in range(k):
            total = 0.0
            for b in range(k):
                total += trans[a * k + b]
            for b in range(k):
                trans[a * k + b] = trans[a * k + b] / total


cdef int _solve(double* m, int k, double* x) noexcept nogil:
    """
    Solve the k by k system with the augmented matrix m (k by k + 1, row major) by
    Gaussian elimination with partial pivoting.  Returns 1 if the matrix is close
    to singular.
    """
    cdef int w = k + 1
    cdef int c, r, j, piv
    cdef double best, v, f
    for c in range(k):
        piv = c
        best = fabs(m[c * w + c])
        for r in range(c + 1, k):
            v = fabs(m[r * w + c])
            if v > best:
                best = v
                piv = r
        if not (best >= 1e-6):
            return 1
        if piv != c:
            for j in range(w):
                v = m[c * w + j]
                m[c * w + j] = m[piv * w + j]
                m[piv * w + j] = v
        for r in range(c + 1, k):
            f = m[r * w + c] / m[c * w + c]
            if f != 0.0:
                for j in range(c, w):
                    m[r * w + j] -= f * m[c * w + j]
    for c in range(k - 1, -1, -1):
        v = m[c * w + k]
        for j in range(c + 1, k):
            v -= m[c * w + j] * x[j]
        x[c] = v / m[c * w + c]
    return 0


cdef int _stationary(
    const double* trans, int k, double* pi, double* work
) noexcept nogil:
    """
    Stationary distribution of the transition matrix by Gaussian elimination.

    Returns 1 if the system is close to singular, when the least squares solution
    of the Python code must be used instead, and 0 otherwise.  work needs
    k * (k + 1) elements.
    """
    cdef int i, j
    cdef double v, total
    cdef int w = k + 1
    # Rows 0..k-2 are the equations of (I - P)' pi = 0, the last row sums pi to 1
    for i in range(k - 1):
        for j in range(k):
            v = -trans[j * k + i]
            if i == j:
                v += 1.0
            work[i * w + j] = v
        work[i * w + k] = 0.0
    for j in range(k):
        work[(k - 1) * w + j] = 1.0
    work[(k - 1) * w + k] = 1.0
    if _solve(work, k, pi) != 0:
        return 1
    total = 0.0
    for i in range(k):
        if pi[i] < 0.0:
            pi[i] = 0.0
        total += pi[i]
    if not isfinite(total) or total <= 0.0:
        for i in range(k):
            pi[i] = 1.0 / k
    else:
        for i in range(k):
            pi[i] = pi[i] / total
    return 0


cdef struct DistConsts:
    double eta
    double lam        # skewness used in the sign term, clipped inside (-1, 1)
    double lam_raw
    double a
    double b
    double c          # log of the constant of the density
    double k0         # log(b) + c
    double half_eta1  # (eta + 1) / 2
    double eta2       # eta - 2
    double ieta2      # 1 / (eta - 2)
    double a_over_b
    double inv_d[3]   # 1 / (1 + s * lam) for s = -1, 0, 1


cdef void _skew_consts(double eta, double lam, DistConsts* d) noexcept nogil:
    cdef double c, a, b, lam_c
    c = lgamma((eta + 1.0) / 2.0) - lgamma(eta / 2.0) - log(3.141592653589793 * (eta - 2.0)) / 2.0
    a = 4.0 * lam * exp(c) * (eta - 2.0) / (eta - 1.0)
    b = (1.0 + 3.0 * lam * lam - a * a) ** 0.5
    lam_c = lam
    if fabs(lam) >= 1.0:
        lam_c = (1.0 if lam > 0.0 else -1.0) * (1.0 - 1e-6)
    d.eta = eta
    d.lam = lam_c
    d.lam_raw = lam
    d.a = a
    d.b = b
    d.c = c
    d.k0 = log(b) + c
    d.half_eta1 = (eta + 1.0) / 2.0
    d.eta2 = eta - 2.0
    d.ieta2 = 1.0 / d.eta2
    d.a_over_b = a / b
    d.inv_d[0] = 1.0 / (1.0 - lam_c)
    d.inv_d[1] = 1.0
    d.inv_d[2] = 1.0 / (1.0 + lam_c)


cdef inline double _sign(double v) noexcept nogil:
    if v > 0.0:
        return 1.0
    if v < 0.0:
        return -1.0
    return 0.0


cdef inline double _skew_ll(double r, double s2, const DistConsts* d) noexcept nogil:
    cdef double z, u
    z = r / sqrt(s2)
    u = (d.b * z + d.a) / (1.0 + _sign(z + d.a / d.b) * d.lam)
    return d.k0 - log(s2) / 2.0 - d.half_eta1 * log(1.0 + u * u / d.eta2)


cdef inline double _normal_ll(double r, double s2) noexcept nogil:
    return -0.5 * (LOG2PI + log(s2) + r * r / s2)


cdef inline double _bounded(double s, double lo, double hi, double* dclip) noexcept nogil:
    """The variance bounds of the recursions and the derivative of the map"""
    dclip[0] = 1.0
    if s < lo:
        dclip[0] = 0.0
        return lo
    elif s > hi:
        if s > DBL_MAX:
            dclip[0] = 0.0
            return hi + 1000.0
        dclip[0] = 1.0 / s
        return hi + log(s / hi)
    return s


cdef int _filter_core(
    const double* params,
    const double* resids,
    double backcast,
    const double* vb,
    Py_ssize_t nobs,
    int k, int p, int o, int q,
    int kind,
    const double* dpar,
    const double* logdens,
    const double* initial,
    double* variances,
    double* predicted,
    double* filtered,
    double* loglik,
    double* smoothed,
    double* trans_out,
    double* dclip_out,
    double* dens_out,
    double* norm_out,
    double* total_out,
    int* irregular,
) noexcept nogil:
    """
    Hamilton filter with the variance recursions and densities fused.

    kind 0: normal, 1: Hansen skew Student's t (dpar = eta, lambda), 2: the
    log-densities are in logdens (nobs by k).  Returns 0 on success and 1 if the
    stationary distribution needs the least squares solution (initial is NULL).
    Outputs that are NULL are not stored.

    The densities are first evaluated without the log and the scaling by the
    largest log-density that makes the recursion safe from underflow.  They are
    used as long as the weighted sum of the densities is in a safe range, and
    otherwise the observation is evaluated with the scaling.
    """
    cdef int size = 1 + p + o + q
    cdef int j, a, b, i, loc, nq
    cdef Py_ssize_t t
    cdef double s, tot, scale, dens, v, norm, lsum, ll_t, x, rs, z, u, logscale
    cdef double dc
    cdef bint finite, nan_seen, fast
    cdef DistConsts dist
    cdef double* buf = <double*> malloc(
        sizeof(double) * (6 * k + k * k + k * (k + 1) + max(q, 1) * k + 8)
    )
    cdef double* trans
    cdef double* work
    cdef double* hist
    cdef double* s2v
    cdef double* ll
    cdef double* prior
    cdef double* f
    cdef double* dd
    cdef double* pi0
    cdef const double* par
    cdef int status = 0
    if buf == NULL:
        return 2
    trans = buf
    work = buf + k * k
    pi0 = work + k * (k + 1)
    s2v = pi0 + k
    ll = s2v + k
    prior = ll + k
    f = prior + k
    dd = f + k
    hist = dd + k
    nq = q if q > 0 else 1
    irregular[0] = 0

    _transition(params + k * size, k, trans)
    if initial != NULL:
        for j in range(k):
            pi0[j] = initial[j]
    else:
        status = _stationary(trans, k, pi0, work)
        if status != 0:
            free(buf)
            return status
    if trans_out != NULL:
        for a in range(k * k):
            trans_out[a] = trans[a]
    if kind == 1:
        _skew_consts(dpar[0], dpar[1], &dist)
    for j in range(k):
        prior[j] = pi0[j]
    lsum = 0.0
    for t in range(nobs):
        # Variance of every regime
        for j in range(k):
            par = params + j * size
            s = par[0]
            loc = 1
            for i in range(p):
                if t - 1 - i < 0:
                    s += par[loc] * backcast
                else:
                    x = resids[t - 1 - i]
                    s += par[loc] * (x * x)
                loc += 1
            for i in range(o):
                if t - 1 - i < 0:
                    s += par[loc] * 0.5 * backcast
                else:
                    x = resids[t - 1 - i]
                    s += par[loc] * (x * x) * (1.0 if x < 0.0 else 0.0)
                loc += 1
            for i in range(q):
                if t - 1 - i < 0:
                    s += par[loc] * backcast
                else:
                    s += par[loc] * hist[((t - 1 - i) % nq) * k + j]
                loc += 1
            s = _bounded(s, vb[2 * t], vb[2 * t + 1], &dc)
            s2v[j] = s
            if dclip_out != NULL:
                dclip_out[t * k + j] = dc
        if q > 0:
            for j in range(k):
                hist[(t % nq) * k + j] = s2v[j]
        if variances != NULL:
            for j in range(k):
                variances[t * k + j] = s2v[j]
        x = resids[t]
        # Densities up to the factor exp(logscale), without scaling by the maximum
        fast = False
        logscale = 0.0
        if kind == 0:
            tot = 0.0
            for j in range(k):
                rs = 1.0 / sqrt(s2v[j])
                dd[j] = exp(-0.5 * (x * x * rs * rs)) * rs
                tot += prior[j] * dd[j]
            logscale = -0.5 * LOG2PI
            fast = tot > FAST_LOW and tot < FAST_HIGH
        elif kind == 1:
            tot = 0.0
            for j in range(k):
                rs = 1.0 / sqrt(s2v[j])
                z = x * rs
                u = (dist.b * z + dist.a) * dist.inv_d[<int>(_sign(z + dist.a_over_b)) + 1]
                dd[j] = exp(dist.k0 - dist.half_eta1 * log(1.0 + u * u * dist.ieta2)) * rs
                tot += prior[j] * dd[j]
            fast = tot > FAST_LOW and tot < FAST_HIGH
        finite = True
        if not fast:
            # The log-densities scaled by the largest, as in the Python code
            if kind == 0:
                for j in range(k):
                    ll[j] = _normal_ll(x, s2v[j])
            elif kind == 1:
                for j in range(k):
                    ll[j] = _skew_ll(x, s2v[j], &dist)
            else:
                for j in range(k):
                    ll[j] = logdens[t * k + j]
            scale = ll[0]
            nan_seen = isnan(scale)
            for j in range(1, k):
                if isnan(ll[j]):
                    nan_seen = True
                elif ll[j] > scale:
                    scale = ll[j]
            if nan_seen:
                finite = False
                scale = 0.0
            else:
                finite = isfinite(scale)
                if not finite:
                    scale = 0.0
            tot = 0.0
            for j in range(k):
                dens = exp(ll[j] - scale)
                if not isfinite(dens):
                    dens = 0.0
                dd[j] = dens
                tot += prior[j] * dens
            logscale = scale
            if not finite or not (tot > 0.0):
                irregular[0] = 1
        if predicted != NULL:
            for j in range(k):
                predicted[t * k + j] = prior[j]
        if dens_out != NULL:
            for j in range(k):
                dens_out[t * k + j] = dd[j]
        if tot > 0.0:
            norm = tot
            for j in range(k):
                f[j] = prior[j] * dd[j] / tot
        else:
            norm = TINY
            for j in range(k):
                f[j] = prior[j]
        if norm_out != NULL:
            norm_out[t] = norm
        if filtered != NULL:
            for j in range(k):
                filtered[t * k + j] = f[j]
        if finite:
            ll_t = log(norm) + logscale
        else:
            ll_t = -INFINITY
        if loglik != NULL:
            loglik[t] = ll_t
        lsum += ll_t
        # Prior of the next observation
        for b in range(k):
            v = 0.0
            for a in range(k):
                v += f[a] * trans[a * k + b]
            ll[b] = v
        for b in range(k):
            prior[b] = ll[b]
    total_out[0] = lsum
    if smoothed != NULL and nobs > 0:
        for j in range(k):
            smoothed[(nobs - 1) * k + j] = filtered[(nobs - 1) * k + j]
        for t in range(nobs - 2, -1, -1):
            for j in range(k):
                v = predicted[(t + 1) * k + j]
                if v > 0.0:
                    ll[j] = smoothed[(t + 1) * k + j] / v
                else:
                    ll[j] = 0.0
            tot = 0.0
            for a in range(k):
                v = 0.0
                for b in range(k):
                    v += trans[a * k + b] * ll[b]
                f[a] = filtered[t * k + a] * v
                tot += f[a]
            if tot > 0.0:
                for a in range(k):
                    smoothed[t * k + a] = f[a] / tot
            else:
                for a in range(k):
                    smoothed[t * k + a] = filtered[t * k + a]
    free(buf)
    return 0


def ms_filter(
    const double[::1] params,
    const double[::1] resids,
    double backcast,
    const double[:, ::1] var_bounds,
    int k, int p, int o, int q,
    int kind,
    const double[::1] dpar,
    const double[:, ::1] logdens,
    const double[::1] initial,
    double[:, ::1] variances,
    double[:, ::1] predicted,
    double[:, ::1] filtered,
    double[::1] loglik,
    double[:, ::1] smoothed,
    double[:, ::1] trans_out,
    double[:, ::1] dclip=None,
    double[:, ::1] dens=None,
    double[::1] norm=None,
):
    """
    Run the Markov-switching filter.

    Returns (status, log-likelihood, irregular).  Status 1 means that the
    stationary distribution is not well determined, and that ``initial`` must be
    given.  Irregular is 1 if the filter is not differentiable at the point, for
    example if an observation has a non-finite log density.  Arrays that are None
    are not computed.
    """
    cdef Py_ssize_t nobs = resids.shape[0]
    cdef double total = 0.0
    cdef int status
    cdef int irr = 0
    cdef const double* ip = NULL
    cdef const double* lp = NULL
    cdef const double* dp = NULL
    cdef double* vp = NULL
    cdef double* pp = NULL
    cdef double* fp = NULL
    cdef double* llp = NULL
    cdef double* sp = NULL
    cdef double* tp = NULL
    cdef double* cp = NULL
    cdef double* np_ = NULL
    cdef double* zp = NULL
    if initial is not None and initial.shape[0] == k:
        ip = &initial[0]
    if kind == 2:
        lp = &logdens[0, 0]
    if kind == 1:
        dp = &dpar[0]
    if variances is not None:
        vp = &variances[0, 0]
    if predicted is not None:
        pp = &predicted[0, 0]
    if filtered is not None:
        fp = &filtered[0, 0]
    if loglik is not None:
        llp = &loglik[0]
    if smoothed is not None:
        sp = &smoothed[0, 0]
    if trans_out is not None:
        tp = &trans_out[0, 0]
    if dclip is not None:
        cp = &dclip[0, 0]
    if dens is not None:
        np_ = &dens[0, 0]
    if norm is not None:
        zp = &norm[0]
    if nobs == 0:
        return 0, 0.0, 0
    with nogil:
        status = _filter_core(
            &params[0], &resids[0], backcast, &var_bounds[0, 0], nobs, k, p, o, q,
            kind, dp, lp, ip, vp, pp, fp, llp, sp, tp, cp, np_, zp, &total, &irr,
        )
    if status == 2:
        raise MemoryError()
    return status, total, irr


cdef double _digamma(double x) noexcept nogil:
    cdef double result = 0.0
    cdef double f
    while x < 10.0:
        result -= 1.0 / x
        x += 1.0
    f = 1.0 / (x * x)
    result += log(x) - 0.5 / x - f * (
        1.0 / 12.0 - f * (1.0 / 120.0 - f * (1.0 / 252.0 - f * (
            1.0 / 240.0 - f * (1.0 / 132.0 - f * (691.0 / 32760.0 - f / 12.0)))))
    )
    return result


cdef int _backward_core(
    const double* params,
    const double* resids,
    double backcast,
    Py_ssize_t nobs,
    int k, int p, int o, int q,
    int kind,
    const double* dpar,
    const double* S,       # variances of the regimes
    const double* DC,      # derivative of the bounds map
    const double* PI,      # predicted probabilities
    const double* F,       # filtered probabilities
    const double* DD,      # densities, in the scale of NORM
    const double* NORM,
    double* grad,          # k * size + k * (k - 1) + ndist
    double* gresid,        # derivative of the log-likelihood in each residual
) noexcept nogil:
    """
    Gradient of the log-likelihood from the stored forward pass.

    Returns 0 on success and 1 if the point is not regular (the caller then
    differentiates numerically).
    """
    cdef int size = 1 + p + o + q
    cdef int nfree = k * (k - 1)
    cdef int nvol = k * size + nfree
    cdef int ndist = 2 if kind == 1 else 0
    cdef int j, a, b, i, loc, rc
    cdef Py_ssize_t t, ns
    cdef double s, tot, v, hbar, sb, dc, x, z, sg, u, uu, Dn, Q, dldz, dlds, dldr
    cdef double h, ecexp, Ceta, a_eta, a_lam, b_eta, b_lam, D_lam
    cdef double u_eta, u_lam, dl_eta, dl_lam, rs, is2, irs, iD, iQ, ib
    cdef double g_eta = 0.0
    cdef double g_lam = 0.0
    cdef DistConsts dist
    cdef double* buf
    cdef double* SB
    cdef double* trans
    cdef double* work
    cdef double* pi0
    cdef double* pbar
    cdef double* G
    cdef double* Gn
    cdef double* hv
    cdef double* tmp
    cdef const double* par
    cdef double* gp
    cdef int w1 = k + 1
    ns = nobs * k
    buf = <double*> malloc(sizeof(double) * (ns + 3 * k * k + 8 * k + k * (k + 1) + 32))
    if buf == NULL:
        return 2
    SB = buf
    trans = SB + ns
    pbar = trans + k * k
    work = pbar + k * k
    pi0 = work + k * (k + 1)
    G = pi0 + k
    Gn = G + k
    hv = Gn + k
    tmp = hv + k

    for i in range(nvol + ndist):
        grad[i] = 0.0
    for t in range(ns):
        SB[t] = 0.0
    for t in range(nobs):
        gresid[t] = 0.0
    for a in range(k * k):
        pbar[a] = 0.0

    _transition(params + k * size, k, trans)
    # Regular only: the free probabilities are probabilities
    for a in range(k):
        tot = 0.0
        for b in range(k - 1):
            v = params[k * size + a * (k - 1) + b]
            if not (v >= 0.0 and v <= 1.0):
                free(buf)
                return 1
            tot += v
        if not (tot <= 1.0 + 1e-12):
            free(buf)
            return 1
    rc = _stationary(trans, k, pi0, work)
    if rc != 0:
        free(buf)
        return 1
    if kind == 1:
        _skew_consts(dpar[0], dpar[1], &dist)
        if not (dist.eta2 > 0.0 and isfinite(dist.b) and isfinite(dist.a)):
            free(buf)
            return 1
        ecexp = exp(dist.c)
        Ceta = 0.5 * (_digamma(dist.half_eta1) - _digamma(dist.eta / 2.0)) - 0.5 / dist.eta2
        a_lam = 4.0 * ecexp * dist.eta2 / (dist.eta - 1.0)
        a_eta = dist.a * (Ceta + 1.0 / dist.eta2 - 1.0 / (dist.eta - 1.0))
        b_lam = (3.0 * dist.lam_raw - dist.a * a_lam) / dist.b
        b_eta = (-dist.a * a_eta) / dist.b
        D_lam = 1.0 if fabs(dist.lam_raw) < 1.0 else 0.0
        ib = 1.0 / dist.b

    for j in range(k):
        Gn[j] = 0.0
    for t in range(nobs - 1, -1, -1):
        for a in range(k):
            v = 0.0
            for b in range(k):
                v += trans[a * k + b] * Gn[b]
            hv[a] = v
        hbar = 0.0
        for a in range(k):
            hbar += F[t * k + a] * hv[a]
        for a in range(k):
            for b in range(k):
                pbar[a * k + b] += F[t * k + a] * Gn[b]
        x = resids[t]
        for j in range(k):
            h = DD[t * k + j] / NORM[t] * (1.0 + hv[j] - hbar)   # adjoint of the prior
            G[j] = h
            h = PI[t * k + j] * h                               # adjoint of the log density
            s = S[t * k + j]
            if kind == 0:
                is2 = 1.0 / s
                dlds = -0.5 * (is2 - x * x * is2 * is2)
                dldr = -x * is2
            else:
                irs = 1.0 / sqrt(s)
                z = x * irs
                sg = _sign(z + dist.a_over_b)
                iD = dist.inv_d[<int>sg + 1]
                u = (dist.b * z + dist.a) * iD
                uu = u * u
                Q = 1.0 + uu * dist.ieta2
                iQ = 1.0 / Q
                dldz = -dist.half_eta1 * 2.0 * u * dist.b * iD * iQ * dist.ieta2
                dlds = (-0.5 - 0.5 * dldz * z) * (irs * irs)
                dldr = dldz * irs
                # u_theta = (b_theta z + a_theta) / Dn - u D_theta / Dn
                u_eta = (b_eta * z + a_eta) * iD
                u_lam = (b_lam * z + a_lam - u * (sg * D_lam)) * iD
                dl_eta = b_eta * ib + Ceta - dist.half_eta1 * iQ * (
                    2.0 * u * u_eta * dist.ieta2 - uu * dist.ieta2 * dist.ieta2
                ) - 0.5 * log(Q)
                dl_lam = b_lam * ib - dist.half_eta1 * iQ * (2.0 * u * u_lam * dist.ieta2)
                g_eta += h * dl_eta
                g_lam += h * dl_lam
            SB[t * k + j] += h * dlds
            gresid[t] += h * dldr
        # Reverse through the variance recursions of time t
        for j in range(k):
            sb = SB[t * k + j] * DC[t * k + j]
            if sb == 0.0:
                continue
            par = params + j * size
            gp = grad + j * size
            gp[0] += sb
            loc = 1
            for i in range(p):
                if t - 1 - i < 0:
                    gp[loc] += sb * backcast
                else:
                    x = resids[t - 1 - i]
                    gp[loc] += sb * (x * x)
                    gresid[t - 1 - i] += sb * par[loc] * 2.0 * x
                loc += 1
            for i in range(o):
                if t - 1 - i < 0:
                    gp[loc] += sb * 0.5 * backcast
                else:
                    x = resids[t - 1 - i]
                    if x < 0.0:
                        gp[loc] += sb * (x * x)
                        gresid[t - 1 - i] += sb * par[loc] * 2.0 * x
                loc += 1
            for i in range(q):
                if t - 1 - i < 0:
                    gp[loc] += sb * backcast
                else:
                    gp[loc] += sb * S[(t - 1 - i) * k + j]
                    SB[(t - 1 - i) * k + j] += sb * par[loc]
                loc += 1
        for j in range(k):
            Gn[j] = G[j]
    # Gn is now the adjoint of the initial distribution.  pi solves M pi = e with
    # M = [(I - P)' rows 0..k-2; ones]; the adjoint w solves M' w = Gn.
    for i in range(k - 1):
        for j in range(k):
            v = -trans[j * k + i]
            if i == j:
                v += 1.0
            work[j * w1 + i] = v
    for j in range(k):
        work[j * w1 + k - 1] = 1.0
    for j in range(k):
        work[j * w1 + k] = Gn[j]
    if _solve(work, k, tmp) != 0:
        free(buf)
        return 1
    for i in range(k - 1):
        for j in range(k):
            pbar[j * k + i] += tmp[i] * pi0[j]
    # Free transition entries: P[a, b] = F[a, b] and P[a, k - 1] = 1 - sum(F[a])
    for a in range(k):
        for b in range(k - 1):
            grad[k * size + a * (k - 1) + b] = pbar[a * k + b] - pbar[a * k + k - 1]
    if kind == 1:
        grad[nvol] = g_eta
        grad[nvol + 1] = g_lam
    free(buf)
    return 0


def ms_backward(
    const double[::1] params,
    const double[::1] resids,
    double backcast,
    int k, int p, int o, int q,
    int kind,
    const double[::1] dpar,
    const double[:, ::1] variances,
    const double[:, ::1] dclip,
    const double[:, ::1] predicted,
    const double[:, ::1] filtered,
    const double[:, ::1] dens,
    const double[::1] norm,
    double[::1] grad,
    double[::1] resid_grad,
):
    """
    Gradient of the log-likelihood with respect to the parameters of the process
    (grad, which includes the distribution parameters) and with respect to the
    residuals (resid_grad), from the arrays of ``ms_filter`` at the same point.

    Returns the status, 1 if the point is not regular.
    """
    cdef Py_ssize_t nobs = resids.shape[0]
    cdef int status
    cdef const double* dp = NULL
    if kind == 1:
        dp = &dpar[0]
    with nogil:
        status = _backward_core(
            &params[0], &resids[0], backcast, nobs, k, p, o, q, kind, dp,
            &variances[0, 0], &dclip[0, 0], &predicted[0, 0], &filtered[0, 0],
            &dens[0, 0], &norm[0], &grad[0], &resid_grad[0],
        )
    if status == 2:
        raise MemoryError()
    return status


def smooth_variance(const double[::1] r2, double lam):
    """
    Two-sided exponentially weighted average of r2 that excludes the current value,
    the mean of the forward and the backward recursions.
    """
    cdef Py_ssize_t n = r2.shape[0]
    cdef Py_ssize_t t
    cdef double acc
    out = np.empty(n)
    cdef double[::1] o = out
    if n == 0:
        return out
    acc = r2[0]
    for t in range(n):
        o[t] = acc
        acc = lam * acc + (1.0 - lam) * r2[t]
    acc = r2[n - 1]
    for t in range(n - 1, -1, -1):
        o[t] = 0.5 * (o[t] + acc)
        acc = lam * acc + (1.0 - lam) * r2[t]
    return out


def variance_bounds(const double[::1] resids):
    """Loose bounds of the conditional variance, as ``VolatilityProcess.variance_bounds``"""
    cdef Py_ssize_t n = resids.shape[0]
    cdef Py_ssize_t t, tau
    cdef double wsum, wt, init, acc, vb, mean, var, maxsq, lower, upper, min_upper, x
    cdef double lam = 0.94
    out = np.empty((n, 2))
    cdef double[:, ::1] o = out
    if n == 0:
        return out
    tau = 75 if n > 75 else n
    wsum = 0.0
    wt = 1.0
    for t in range(tau):
        wsum += wt
        wt *= lam
    init = 0.0
    wt = 1.0
    for t in range(tau):
        init += (wt / wsum) * resids[t] * resids[t]
        wt *= lam
    maxsq = 0.0
    mean = 0.0
    for t in range(n):
        x = resids[t]
        mean += x
        if x * x > maxsq:
            maxsq = x * x
    mean = mean / n
    var = 0.0
    for t in range(n):
        x = resids[t] - mean
        var += x * x
    var = var / n
    min_upper = 1.0 + maxsq
    lower = var / 1e8
    upper = 1e7 * (1.0 + maxsq)
    acc = init
    for t in range(n):
        # sigma2[t] = (1 - lam) * resids[t - 1] ** 2 + lam * sigma2[t - 1]
        if t == 0:
            vb = (1.0 - lam) * init + lam * init
        else:
            vb = (1.0 - lam) * (resids[t - 1] * resids[t - 1]) + lam * acc
        acc = vb
        o[t, 0] = vb / 1e6
        o[t, 1] = vb * 1e6
        if o[t, 0] < lower:
            o[t, 0] = lower
        if o[t, 1] < min_upper:
            o[t, 1] = min_upper
        if o[t, 1] > upper:
            o[t, 1] = upper
    return out


def regime_order(const double[::1] params, int k, int p, int o, int q):
    """
    Order of the regimes by the unconditional variance, ties broken by omega.

    Returns None if a key is not a number.
    """
    cdef int size = 1 + p + o + q
    cdef int j, i, a, b, tmp
    cdef double pers, pers_g, pers_b, denom
    cdef double[16] unc
    cdef double[16] om
    cdef int[16] order
    if k > 16:
        return None
    for j in range(k):
        pers = 0.0
        for i in range(p):
            pers += params[j * size + 1 + i]
        pers_g = 0.0
        for i in range(o):
            pers_g += params[j * size + 1 + p + i]
        pers_b = 0.0
        for i in range(q):
            pers_b += params[j * size + 1 + p + o + i]
        denom = 1.0 - (pers + 0.5 * pers_g + pers_b)
        om[j] = params[j * size]
        if denom > 0.0:
            unc[j] = om[j] / denom
        else:
            unc[j] = INFINITY
        if isnan(unc[j]) or isnan(om[j]):
            return None
        order[j] = j
    # stable insertion sort by (unc, om)
    for a in range(1, k):
        tmp = order[a]
        b = a - 1
        while b >= 0 and (unc[order[b]] > unc[tmp] or (unc[order[b]] == unc[tmp] and om[order[b]] > om[tmp])):
            order[b + 1] = order[b]
            b -= 1
        order[b + 1] = tmp
    return [order[j] for j in range(k)]
