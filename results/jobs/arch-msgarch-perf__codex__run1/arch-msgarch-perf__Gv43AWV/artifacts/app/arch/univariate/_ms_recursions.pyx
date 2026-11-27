#!python
"""Serial recursions for Markov-switching volatility models."""
import sys

import numpy as np
from libc.float cimport DBL_MIN
from libc.math cimport fabs, isfinite


cdef bint MS_COMPENSATED = sys.version_info >= (3, 12)


cdef inline double ms_sum(const double[::1] values, Py_ssize_t n):
    # Match the compensated float summation used by Python 3.12 and later.
    cdef double hi = 0.0, lo = 0.0, x, total
    cdef Py_ssize_t j
    for j in range(n):
        x = values[j]
        total = hi + x
        if fabs(hi) >= fabs(x):
            lo += (hi - total) + x
        else:
            lo += (x - total) + hi
        hi = total
    return hi + lo if lo != 0.0 and isfinite(lo) else hi


cdef inline double ms_sum3(double x, double y, double z):
    cdef double hi, lo, total
    if not MS_COMPENSATED:
        return (x + y) + z
    hi = x + y
    lo = ((x - hi) + y) if fabs(x) >= fabs(y) else ((y - hi) + x)
    total = hi + z
    lo += ((hi - total) + z) if fabs(hi) >= fabs(z) else ((z - total) + hi)
    return total + lo if lo != 0.0 and isfinite(lo) else total


def ms_filter(const double[:, ::1] densities,
              const double[:, ::1] transition,
              const double[::1] initial):
    """Hamilton recursion on scaled densities with per-observation normalization."""
    cdef Py_ssize_t n = densities.shape[0], k = densities.shape[1]
    cdef Py_ssize_t t, a, b
    cdef double c, f0, f1, f2, a0, a1, a2, j0, j1, j2
    cdef double tiny = DBL_MIN
    cdef double[::1] norm = np.empty(n)
    cdef double[:, ::1] predicted = np.empty((n, k))
    cdef double[:, ::1] filtered = np.empty((n, k))
    cdef double[::1] prob, joint, products
    if k == 2:
        a0, a1 = initial[0], initial[1]
        for t in range(n):
            j0 = a0 * densities[t, 0]
            j1 = a1 * densities[t, 1]
            c = j0 + j1
            predicted[t, 0], predicted[t, 1] = a0, a1
            if c > 0.0:
                f0, f1 = j0 / c, j1 / c
            else:
                f0, f1 = a0, a1
                c = tiny
            filtered[t, 0], filtered[t, 1] = f0, f1
            norm[t] = c
            a0 = f0 * transition[0, 0] + f1 * transition[1, 0]
            a1 = f0 * transition[0, 1] + f1 * transition[1, 1]
    elif k == 3:
        a0, a1, a2 = initial[0], initial[1], initial[2]
        for t in range(n):
            j0 = a0 * densities[t, 0]
            j1 = a1 * densities[t, 1]
            j2 = a2 * densities[t, 2]
            c = ms_sum3(j0, j1, j2)
            predicted[t, 0], predicted[t, 1], predicted[t, 2] = a0, a1, a2
            if c > 0.0:
                f0, f1, f2 = j0 / c, j1 / c, j2 / c
            else:
                f0, f1, f2 = a0, a1, a2
                c = tiny
            filtered[t, 0], filtered[t, 1], filtered[t, 2] = f0, f1, f2
            norm[t] = c
            a0 = ms_sum3(f0 * transition[0, 0], f1 * transition[1, 0],
                         f2 * transition[2, 0])
            a1 = ms_sum3(f0 * transition[0, 1], f1 * transition[1, 1],
                         f2 * transition[2, 1])
            a2 = ms_sum3(f0 * transition[0, 2], f1 * transition[1, 2],
                         f2 * transition[2, 2])
    else:
        prob = np.array(initial, copy=True)
        joint = np.empty(k)
        products = np.empty(k)
        for t in range(n):
            c = 0.0
            for a in range(k):
                predicted[t, a] = prob[a]
                joint[a] = prob[a] * densities[t, a]
                c += joint[a]
            if MS_COMPENSATED:
                c = ms_sum(joint, k)
            norm[t] = c if c > 0.0 else tiny
            for a in range(k):
                filtered[t, a] = joint[a] / c if c > 0.0 else prob[a]
            for b in range(k):
                c = 0.0
                for a in range(k):
                    products[a] = filtered[t, a] * transition[a, b]
                    c += products[a]
                prob[b] = ms_sum(products, k) if MS_COMPENSATED else c
    return np.asarray(norm), np.asarray(predicted), np.asarray(filtered)


def ms_smoother(const double[:, ::1] filtered,
                const double[:, ::1] predicted,
                const double[:, ::1] transition):
    """Backward Kim recursion, including unreachable-state handling."""
    cdef Py_ssize_t n = filtered.shape[0], k = filtered.shape[1]
    cdef Py_ssize_t t, a, b
    cdef double total, value
    cdef double[:, ::1] smoothed = np.empty((n, k))
    cdef double[::1] ratio = np.empty(k)
    if n == 0:
        return np.asarray(smoothed)
    for a in range(k):
        smoothed[n-1, a] = filtered[n-1, a]
    for t in range(n-2, -1, -1):
        for b in range(k):
            ratio[b] = (smoothed[t+1, b] / predicted[t+1, b]
                        if predicted[t+1, b] > 0.0 else 0.0)
        total = 0.0
        for a in range(k):
            value = 0.0
            for b in range(k):
                value += transition[a, b] * ratio[b]
            smoothed[t, a] = filtered[t, a] * value
            total += smoothed[t, a]
        for a in range(k):
            smoothed[t, a] = (smoothed[t, a] / total
                              if total > 0.0 else filtered[t, a])
    return np.asarray(smoothed)
