# cython: language_level=3, boundscheck=False, wraparound=False, cdivision=True
import numpy as np
cimport numpy as np
from libc.math cimport exp, log, fabs, sqrt, pow, lgamma

cdef double[:] _DUMMY = np.empty(1, dtype=np.float64)

cdef inline double _run_asym_comp_garch(
    const double[:] r,
    const double[:] r2_tgt,
    const double[:] w,
    double mu,
    double omega,
    double a1p, double a1n,
    double a2p, double a2n,
    double beta,
    double q_weight,
    double q_rho,
    double winsor_z,
    double init_var,
    double nu,
    Py_ssize_t burn,
    int mode,
    double[:] out_h
) noexcept nogil:
    cdef Py_ssize_t n = r.shape[0]
    cdef double cur_h = init_var
    cdef double cur_q = init_var
    cdef double e1 = 0.0, e2 = 0.0
    cdef double s1 = init_var, s2 = init_var
    cdef double u1, u2, base, raw2, cap2 = winsor_z * winsor_z
    cdef double acc = 0.0, wsum = 0.0, x, wt
    cdef double c_term = 0.0, half_nup1 = 0.0, num2 = 1.0
    cdef Py_ssize_t t

    if mode == 2:
        c_term = lgamma(0.5 * (nu + 1.0)) - lgamma(0.5 * nu) - 0.5 * log(3.14159265358979323846 * (nu - 2.0))
        half_nup1 = 0.5 * (nu + 1.0)
        num2 = nu - 2.0

    for t in range(n):
        if mode == 3:
            out_h[t] = cur_h
        elif t >= burn:
            wt = w[t]
            if mode == 1:
                x = r2_tgt[t] / cur_h
                acc += wt * (x - log(x) - 1.0)
                wsum += wt
            elif mode == 2:
                raw2 = (r[t] - mu) * (r[t] - mu)
                acc += wt * (-c_term + 0.5 * log(cur_h) + half_nup1 * log(1.0 + raw2 / (num2 * cur_h)))
                wsum += wt

        e2 = e1
        s2 = s1
        e1 = r[t] - mu
        raw2 = e1 * e1
        if winsor_z > 0.0:
            s1 = raw2 * (1.0 + 1.5 / (cap2 + 1e-12)) / (1.0 + raw2 / (cap2 * cur_h + 1e-30))
        else:
            s1 = raw2

        cur_q = (1.0 - q_rho) * s1 + q_rho * cur_q
        if cur_q < 1e-10 * init_var:
            cur_q = 1e-10 * init_var
        elif cur_q > 1e5 * init_var:
            cur_q = 1e5 * init_var

        u1 = (a1p if e1 >= 0.0 else a1n) * s1
        if t >= 1:
            u2 = (a2p if e2 >= 0.0 else a2n) * s2
        else:
            u2 = 0.5 * (a2p + a2n) * init_var

        base = omega * ((1.0 - q_weight) * 1.0 + q_weight * cur_q)
        cur_h = base + u1 + u2 + beta * cur_h
        if cur_h < 1e-10 * init_var:
            cur_h = 1e-10 * init_var
        elif cur_h > 1e5 * init_var:
            cur_h = 1e5 * init_var

    if mode == 0 or mode == 3:
        return cur_h
    return acc / (wsum + 1e-30)

def obj_asym_comp_garch(const double[:] r, const double[:] r2_tgt, const double[:] w,
                        double mu, double omega, double a1p, double a1n, double a2p, double a2n,
                        double beta, double q_weight, double q_rho, double winsor_z,
                        double init_var, double nu, Py_ssize_t burn, int loss_mode):
    cdef double[:] dummy = _DUMMY
    return _run_asym_comp_garch(r, r2_tgt, w, mu, omega, a1p, a1n, a2p, a2n, beta, q_weight, q_rho, winsor_z, init_var, nu, burn, loss_mode, dummy)

def filter_asym_comp_garch(const double[:] r, double mu, double omega, double a1p, double a1n, double a2p, double a2n,
                           double beta, double q_weight, double q_rho, double winsor_z, double init_var):
    cdef Py_ssize_t n = r.shape[0]
    cdef np.ndarray[np.float64_t, ndim=1] out_h = np.empty(n, dtype=np.float64)
    cdef double h_next = _run_asym_comp_garch(r, r, r, mu, omega, a1p, a1n, a2p, a2n, beta, q_weight, q_rho, winsor_z, init_var, 8.0, 0, 3, out_h)
    return out_h, h_next


cdef inline double _run_asym_tarch(
    const double[:] r,
    const double[:] r2_tgt,
    const double[:] w,
    double mu,
    double omega,
    double a1p, double a1n,
    double a2p, double a2n,
    double beta,
    double power,
    double q_weight,
    double q_rho,
    double winsor_z,
    double init_var,
    double nu,
    Py_ssize_t burn,
    int mode,
    double[:] out_h
) noexcept nogil:
    cdef Py_ssize_t n = r.shape[0]
    cdef double half_p = 0.5 * power
    cdef double inv_half_p = 2.0 / power
    cdef double init_sig = pow(init_var, half_p)
    cdef double cur_sig = init_sig
    cdef double cur_q = init_sig
    cdef double cur_h = init_var
    cdef double e1 = 0.0, e2 = 0.0
    cdef double m1 = init_sig, m2 = init_sig
    cdef double ae, cap_abs, u1, u2, base, raw2, x, wt
    cdef double acc = 0.0, wsum = 0.0
    cdef double c_term = 0.0, half_nup1 = 0.0, num2 = 1.0
    cdef Py_ssize_t t

    if mode == 2:
        c_term = lgamma(0.5 * (nu + 1.0)) - lgamma(0.5 * nu) - 0.5 * log(3.14159265358979323846 * (nu - 2.0))
        half_nup1 = 0.5 * (nu + 1.0)
        num2 = nu - 2.0

    for t in range(n):
        if mode == 3:
            out_h[t] = cur_h
        elif t >= burn:
            wt = w[t]
            if mode == 1:
                x = r2_tgt[t] / cur_h
                acc += wt * (x - log(x) - 1.0)
                wsum += wt
            elif mode == 2:
                raw2 = (r[t] - mu) * (r[t] - mu)
                acc += wt * (-c_term + 0.5 * log(cur_h) + half_nup1 * log(1.0 + raw2 / (num2 * cur_h)))
                wsum += wt

        e2 = e1
        m2 = m1
        e1 = r[t] - mu
        ae = fabs(e1)
        if winsor_z > 0.0:
            cap_abs = winsor_z * sqrt(cur_h + 1e-30)
            ae = ae / sqrt(1.0 + (ae * ae) / (cap_abs * cap_abs + 1e-30))
        if power == 1.0:
            m1 = ae
        elif power == 2.0:
            m1 = ae * ae
        else:
            m1 = pow(ae + 1e-15, power)

        cur_q = (1.0 - q_rho) * m1 + q_rho * cur_q
        if cur_q < 1e-8 * init_sig:
            cur_q = 1e-8 * init_sig
        elif cur_q > 1e4 * init_sig:
            cur_q = 1e4 * init_sig

        u1 = (a1p if e1 >= 0.0 else a1n) * m1
        if t >= 1:
            u2 = (a2p if e2 >= 0.0 else a2n) * m2
        else:
            u2 = 0.5 * (a2p + a2n) * init_sig

        base = omega * ((1.0 - q_weight) * 1.0 + q_weight * cur_q)
        cur_sig = base + u1 + u2 + beta * cur_sig
        if cur_sig < 1e-8 * init_sig:
            cur_sig = 1e-8 * init_sig
        elif cur_sig > 1e4 * init_sig:
            cur_sig = 1e4 * init_sig

        if power == 1.0:
            cur_h = cur_sig * cur_sig
        elif power == 2.0:
            cur_h = cur_sig
        else:
            cur_h = pow(cur_sig, inv_half_p)

    if mode == 0 or mode == 3:
        return cur_h
    return acc / (wsum + 1e-30)

def obj_asym_tarch(const double[:] r, const double[:] r2_tgt, const double[:] w,
                   double mu, double omega, double a1p, double a1n, double a2p, double a2n,
                   double beta, double power, double q_weight, double q_rho, double winsor_z,
                   double init_var, double nu, Py_ssize_t burn, int loss_mode):
    cdef double[:] dummy = _DUMMY
    return _run_asym_tarch(r, r2_tgt, w, mu, omega, a1p, a1n, a2p, a2n, beta, power, q_weight, q_rho, winsor_z, init_var, nu, burn, loss_mode, dummy)

def filter_asym_tarch(const double[:] r, double mu, double omega, double a1p, double a1n, double a2p, double a2n,
                      double beta, double power, double q_weight, double q_rho, double winsor_z, double init_var):
    cdef Py_ssize_t n = r.shape[0]
    cdef np.ndarray[np.float64_t, ndim=1] out_h = np.empty(n, dtype=np.float64)
    cdef double h_next = _run_asym_tarch(r, r, r, mu, omega, a1p, a1n, a2p, a2n, beta, power, q_weight, q_rho, winsor_z, init_var, 8.0, 0, 3, out_h)
    return out_h, h_next
