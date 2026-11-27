"""Real float kernels for the fixed precision context.

Series use a fixed binary scale with guard bits, independent of context precision.
This provides guard bits for alternating sums without involving libmp.
"""
import math

_BITS = 128
_ONE = 1 << _BITS


def hyp1f1(a, b, x):
    # Kummer's transformation turns negative arguments into a nonalternating
    # series, unless b-a is negative. Keep that subtraction exact when using
    # the guarded series (particularly near terminating parameters).
    if x < 0:
        if b - a <= 0:
            return math.exp(x) * _hypseries(int(b * _ONE) - int(a * _ONE), int(b * _ONE), int(-x * _ONE))
        return math.exp(x) * _kummer_positive(a, b, -x)
    if a < 0:
        return _hypseries(int(a * _ONE), int(b * _ONE), int(x * _ONE))
    t = a / b * x
    terms = [1.0, t]
    total = 1.0 + t
    difference = a - b
    for k in range(1, 1000):
        t *= (1 + difference / (b + k)) * x / (k + 1)
        terms.append(t)
        total += t
        if t < total * 1e-17:
            break
    return math.fsum(terms)


def _kummer_positive(a, b, x):
    # (b-a+k)/(b+k) = 1-a/(b+k): avoid rounding b-a at
    # every step of this long, nonalternating series.
    t = (b - a) / b * x
    terms = [1.0, t]
    total = 1.0 + t
    for k in range(1, 1000):
        t *= (1 - a / (b + k)) * x / (k + 1)
        terms.append(t)
        total += t
        if t < total * 1e-17:
            break
    return math.fsum(terms)



def _hypseries(A, B, X):
    # Remove common binary factors to keep the recurrence's integers small.
    common = (A | B) & -(A | B)
    A //= common
    B //= common
    step = _ONE // common
    common = X & -X
    if not common:
        return 1.0
    X //= common
    den = _ONE // common
    t = s = _ONE
    for k in range(1000):
        t = t * (A + k * step) * X // ((B + k * step) * (k + 1) * den)
        s += t
        if abs(t) < max(1, abs(s) >> 80):
            break
    return s / _ONE


def _jy(v, x):
    # Hankel expansion for Struve's oscillatory part (x >= 25, |v| <= 6).
    # Stop at the least term if the asymptotic series starts diverging.
    mu = 4 * v * v
    t = 1.0
    p = 1.0
    q = 0.0
    old = 1.0
    for k in range(1, 100):
        t *= (mu - (2 * k - 1) ** 2) / (8 * k * x)
        if abs(t) > old:
            break
        old = abs(t)
        if k % 2:
            q += (-1) ** ((k - 1) // 2) * t
        else:
            p += (-1) ** (k // 2) * t
        if abs(t) < 1e-18:
            break
    # Form the phase from sin(x), cos(x) without rounding x - phase.
    s, c = (math.sin(x), math.cos(x))
    phase = math.pi * (v / 2 + 0.25)
    sp, cp = (math.sin(phase), math.cos(phase))
    co = c * cp + s * sp
    si = s * cp - c * sp
    scale = math.sqrt(2 / (math.pi * x))
    return (scale * (co * p - si * q), scale * (si * p + co * q))


def besselj(v, x):
    # Use the defining series below the transition, and upward recurrence
    # from fractional orders in the oscillatory region. Guard bits in both
    # the seeds and recurrence preserve relative accuracy near zeros.
    if x == 0:
        return 1.0 if v == 0 else 0.0
    if x < 36 or x <= v:
        return _jseries(v, x)
    n = int(v)
    f = v - n
    j0, j1 = _jbases(f, x)
    if n == 0:
        return j0 / _ONE * math.sqrt(2 / (math.pi * x))
    F = int(f * _ONE)
    X = int(x * _ONE)
    for k in range(1, n):
        j0, j1 = (j1, 2 * (F + k * _ONE) * j1 // X - j0)
    return j1 / _ONE * math.sqrt(2 / (math.pi * x))


def _jseries(v, x):
    # Form the squared argument and order increments before rounding.
    one = 1 << 192 if x > 24 else _ONE
    V = int(v * one)
    X = int(x * one)
    t = s = one
    for k in range(1, 500):
        t = -(t * X * X // (4 * k * one * (V + k * one)))
        s += t
        if abs(t) < max(1, abs(s) >> 105):
            break
    # gamma(v+1) would round v+1 before evaluating the gamma function.
    gamma = v * math.gamma(v) if v >= 0.5 else math.gamma(v + 1)
    return (s / one) * ((x / 2) ** v / gamma)

# 48-point Gauss-Legendre rule on [-1, 1].
_GL48 = (
    (-0.9987710072524261, 0.0031533460523058385),
    (-0.9935301722663508, 0.0073275539012762625),
    (-0.9841245837228269, 0.01147723457923454),
    (-0.9705915925462473, 0.015579315722943849),
    (-0.9529877031604309, 0.01961616045735553),
    (-0.9313866907065543, 0.02357076083932438),
    (-0.9058791367155696, 0.027426509708356948),
    (-0.8765720202742479, 0.03116722783279809),
    (-0.8435882616243935, 0.03477722256477044),
    (-0.8070662040294426, 0.03824135106583071),
    (-0.7671590325157404, 0.04154508294346475),
    (-0.7240341309238146, 0.04467456085669428),
    (-0.6778723796326639, 0.04761665849249048),
    (-0.6288673967765136, 0.05035903555385447),
    (-0.5772247260839727, 0.05289018948519367),
    (-0.523160974722233, 0.055199503699984165),
    (-0.4669029047509584, 0.057277292100403214),
    (-0.4086864819907167, 0.059114839698395635),
    (-0.34875588629216075, 0.06070443916589388),
    (-0.28736248735545555, 0.062039423159892665),
    (-0.22476379039468905, 0.06311419228625402),
    (-0.1612223560688917, 0.06392423858464819),
    (-0.0970046992094627, 0.06446616443595009),
    (-0.03238017096286936, 0.06473769681268392),
    (0.03238017096286936, 0.06473769681268392),
    (0.0970046992094627, 0.06446616443595009),
    (0.1612223560688917, 0.06392423858464819),
    (0.22476379039468905, 0.06311419228625402),
    (0.28736248735545555, 0.062039423159892665),
    (0.34875588629216075, 0.06070443916589388),
    (0.4086864819907167, 0.059114839698395635),
    (0.4669029047509584, 0.057277292100403214),
    (0.523160974722233, 0.055199503699984165),
    (0.5772247260839727, 0.05289018948519367),
    (0.6288673967765136, 0.05035903555385447),
    (0.6778723796326639, 0.04761665849249048),
    (0.7240341309238146, 0.04467456085669428),
    (0.7671590325157404, 0.04154508294346475),
    (0.8070662040294426, 0.03824135106583071),
    (0.8435882616243935, 0.03477722256477044),
    (0.8765720202742479, 0.03116722783279809),
    (0.9058791367155696, 0.027426509708356948),
    (0.9313866907065543, 0.02357076083932438),
    (0.9529877031604309, 0.01961616045735553),
    (0.9705915925462473, 0.015579315722943849),
    (0.9841245837228269, 0.01147723457923454),
    (0.9935301722663508, 0.0073275539012762625),
    (0.9987710072524261, 0.0031533460523058385),
)


def besselk(v, x):
    # K_f(x) = integral exp(-x*cosh(t))*cosh(f*t) dt. Integrate only
    # fractional orders, then recur upward; this keeps the integrands broad
    # even when v is large. The omitted tail is far below float precision.
    n = int(v)
    f = v - n
    top = math.acosh(1 + (48 + (f + 1) * (math.asinh((f + 1) / x) + 3)) / x)
    half = top / 2
    sums = []
    adjacent = []
    for node, w in _GL48:
        t = half * (node + 1)
        # Factor out exp(-x); sinh(t/2) avoids cancellation in cosh(t)-1.
        sh = math.sinh(t / 2)
        e = w * math.exp(-2 * x * sh * sh)
        sums.append(e * math.cosh(f * t))
        adjacent.append(e * math.cosh((f + 1) * t))
    scale = half * math.exp(-x)
    s = math.fsum(sums) * scale
    r = math.fsum(adjacent) * scale
    if n == 0:
        return s
    for k in range(1, n):
        s, r = (r, s + 2 * (f + k) / x * r)
    return r
# 24-point Gauss-Laguerre rule for the weight exp(-u) on [0, infinity).
_LAG24 = (
    (0.05901985218150798, 0.14281197333478185),
    (0.31123914619848375, 0.2587741075174239),
    (0.7660969055459367, 0.2588067072728698),
    (1.4255975908036131, 0.18332268897777804),
    (2.2925620586321904, 0.0981662726299189),
    (3.3707742642089977, 0.040732478151408645),
    (4.665083703467171, 0.013226019405120156),
    (6.1815351187367655, 0.0033693490584783036),
    (7.927539247172152, 0.0006721625640935479),
    (9.912098015077706, 0.00010446121465927518),
    (12.146102711729766, 1.2544721977993332e-05),
    (14.642732289596674, 1.15131581273728e-06),
    (17.417992646508978, 7.96081295913363e-08),
    (20.491460082616424, 4.0728589875499996e-09),
    (23.887329848169735, 1.507008226292585e-10),
    (27.635937174332717, 3.917736515058451e-12),
    (31.776041352374722, 6.894181052958085e-14),
    (36.35840580165162, 7.819800382459448e-16),
    (41.45172048487077, 5.3501888130100375e-18),
    (47.153106445156325, 2.0105174645555034e-20),
    (53.60857454469507, 3.6057658645529593e-23),
    (61.05853144721876, 2.4518188458784027e-26),
    (69.96224003510503, 4.088301593680658e-30),
    (81.49827923394889, 5.575345788328357e-35),
)


def struveh(v, x):
    if x == 0:
        return 0.0
    if x >= 25:
        # H_v - Y_v = 2*(x/2)^v/(sqrt(pi)*gamma(v+1/2)*x)
        #             * integral exp(-u)*(1+(u/x)^2)^(v-1/2) du.
        correction = math.fsum((w * (1 + (u / x) ** 2) ** (v - 0.5) for u, w in _LAG24))
        correction *= 2 * (x / 2) ** v / (math.sqrt(math.pi) * math.gamma(v + 0.5) * x)
        y = _jy(v, x)[1]
        result = y + correction
        if abs(result) > 1e-6 * max(abs(y), abs(correction)):
            return result
        # Close to a zero, cancellation in H=Y+correction needs more guards.
    one = 1 << (512 if x >= 25 else 192)
    V = int(v * one)
    X = int(x * one)
    t = s = one
    for k in range(300):
        t = -(t * X * X // ((2 * k + 3) * 2 * one * (V + (k + 1) * one + one // 2)))
        s += t
        if abs(t) < max(1, abs(s) >> 105):
            break
    return s / one * (x / 2) ** (v + 1) / (math.sqrt(math.pi) / 2 * math.gamma(v + 1.5))

# floor(pi * 2**128), shared by the guarded phase reductions.
_PI = 1069028584064966747859680373161870783300


def _pq(V, X):
    # Guarded Hankel coefficients, used only at x >= 36 and small order.
    mu = 4 * V * V // _ONE
    t = p = _ONE
    q = 0
    old = _ONE
    for k in range(1, 150):
        t = t * (mu - (2 * k - 1) ** 2 * _ONE) // (8 * k * X)
        if abs(t) > old:
            break
        old = abs(t)
        if k % 2:
            q += (-1) ** ((k - 1) // 2) * t
        else:
            p += (-1) ** (k // 2) * t
        if abs(t) < _ONE >> 105:
            break
    return (p, q)


def _jbases(v, x):
    # Reduce the phase with a guarded pi, then evaluate sin and cos together.
    # The same phase gives both adjacent orders, differing by pi/2.
    V = int(v * _ONE)
    X = int(x * _ONE)
    p, q = _pq(V, X)
    p1, q1 = _pq(V + _ONE, X)
    phase = (X - _PI * (2 * V + _ONE) // (4 * _ONE)) % (2 * _PI)
    quadrant = (phase + _PI // 4) // (_PI // 2)
    phase -= quadrant * (_PI // 2)
    square = phase * phase // _ONE
    st = ss = phase
    ct = cs = _ONE
    for k in range(1, 30):
        st = -st * square // (_ONE * (2 * k) * (2 * k + 1))
        ct = -ct * square // (_ONE * (2 * k - 1) * (2 * k))
        ss += st
        cs += ct
        if abs(st) + abs(ct) < 4:
            break
    quadrant %= 4
    if quadrant == 1:
        cs, ss = (-ss, cs)
    elif quadrant == 2:
        cs, ss = (-cs, -ss)
    elif quadrant == 3:
        cs, ss = (ss, -cs)
    return ((cs * p - ss * q) // _ONE, (ss * p1 + cs * q1) // _ONE)
