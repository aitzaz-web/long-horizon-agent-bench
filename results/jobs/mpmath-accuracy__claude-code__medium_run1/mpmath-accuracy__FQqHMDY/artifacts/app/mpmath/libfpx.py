# generated constants
_K = 160
_PIK = 4591442807048218921384805199743311128454155024418
_RG = (
    1.0, 0.5772156649015329, -0.6558780715202539,
    -0.04200263503409524, 0.16653861138229148, -0.04219773455554433,
    -0.009621971527876973, 0.0072189432466631, -0.0011651675918590652,
    -0.00021524167411495098, 0.0001280502823881162, -2.013485478078824e-05,
    -1.2504934821426706e-06, 1.133027231981696e-06, -2.056338416977607e-07,
    6.116095104481416e-09, 5.002007644469223e-09, -1.18127457048702e-09,
    1.0434267116911005e-10, 7.782263439905071e-12, -3.696805618642206e-12,
    5.100370287454476e-13, -2.0583260535665066e-14, -5.348122539423018e-15,
    1.2267786282382608e-15,
)
_PI1024 = 564761954589225707805991791758717699899725517476798760585760506249865637166479032937641721968350944691629563553162254033056622881636218222390035388055730497214533175237742571995138216179167202996589677565806136802239740054512810376176880939459684849440036564481840965898175116774184595027699614821228907810409
_LAG12 = (
    (0.11572211735802068, 0.2647313710554432),
    (0.6117574845151307, 0.37775927587313796),
    (1.5126102697764188, 0.24408201131987756),
    (2.8337513377435073, 0.09044922221168093),
    (4.5992276394183484, 0.020102381154634096),
    (6.844525453115177, 0.0026639735418653157),
    (9.621316842456867, 0.00020323159266299939),
    (13.006054993306348, 8.365055856819799e-06),
    (17.116855187462257, 1.6684938765409103e-07),
    (22.151090379397004, 1.342391030515004e-09),
    (28.487967250984, 3.0616016350350207e-12),
    (37.09912104446692, 8.148077467426241e-16),
)
_LAG16 = (
    (0.08764941047892784, 0.206151714957801),
    (0.46269632891508083, 0.3310578549508842),
    (1.141057774831227, 0.26579577764421414),
    (2.1292836450983805, 0.13629693429637754),
    (3.4370866338932067, 0.04732892869412522),
    (5.078018614549768, 0.011299900080339454),
    (7.070338535048234, 0.0018490709435263109),
    (9.438314336391938, 0.00020427191530827845),
    (12.21422336886616, 1.4844586873981299e-05),
    (15.441527368781617, 6.828319330871199e-07),
    (19.180156856753136, 1.8810248410796733e-08),
    (23.515905693991908, 2.8623502429738814e-10),
    (28.57872974288214, 2.1270790332241028e-12),
    (34.58339870228662, 6.297967002517868e-15),
    (41.94045264768833, 5.050473700035513e-18),
    (51.70116033954332, 4.161462370372855e-22),
)
"""Accurate float64 implementations of selected special functions (fp context).

Pure Python floats / ints; never touches the arbitrary precision libraries.
"""
import math
from math import isqrt as _isqrt, sin as _sin, cos as _cos, exp as _exp, sqrt as _sqrt, log as _log, ldexp as _ldexp, floor as _floor

_HP = _PIK >> 1
_QP = _PIK >> 2
_SQRT2_PI = 0.7978845608028654        # sqrt(2/pi)
_SQRTPI = 1.7724538509055159
_INV_PI = 0.3183098861837907
_EPS = 1.1102230246251565e-16


def _gamma1p(z):
    """Gamma(1+z), |z| <= 1/2."""
    rg = _RG
    s = rg[24]
    for i in range(23, -1, -1):
        s = s * z + rg[i]
    return 1.0 / s


def _gamma_nus(nu, s):
    """Gamma(nu + s) for s in {0.5, 1.0, 1.5} (nu >= 0 a float), without
    rounding the argument."""
    n = int(nu)
    mu = nu - n
    if s == 1.0:
        base = mu + 1.0
        g = _gamma1p(mu) if mu < 0.5 else mu * _gamma1p(mu - 1.0)
    else:
        base = mu + s
        # base in [0.5, 2.0)
        if base < 1.5:
            g = _gamma1p(base - 1.0)
        else:
            g = (base - 1.0) * _gamma1p(base - 2.0)
    for i in range(n):
        g *= base + i
    return g


def _chi(x, nu):
    """sin, cos of x - (nu/2 + 1/4) pi, accurately (x, nu >= 0 floats)."""
    xn, xd = x.as_integer_ratio()
    nn, nd = nu.as_integer_ratio()
    chi = (xn << _K) // xd - ((((2 * nn + nd) << _K) // (4 * nd) * _PIK) >> _K)
    q, r = divmod(chi + _QP, _HP)
    r -= _QP
    rhi = r / (1 << _K)
    rlo = (r - int(_ldexp(rhi, _K))) / (1 << _K)
    sr = _sin(rhi)
    cr = _cos(rhi)
    s0 = sr + rlo * cr
    c0 = cr - rlo * sr
    q &= 3
    if q == 0:
        return s0, c0
    if q == 1:
        return c0, -s0
    if q == 2:
        return -s0, -c0
    return -c0, s0


def _hankel_pq(nu, x):
    """Hankel asymptotic P, Q; returns (P, Q, last_term)."""
    mu = 4.0 * nu * nu
    t = 1.0
    P = 1.0
    Q = 0.0
    k = 1
    x8 = 8.0 * x
    prev = 1e300
    while k < 200:
        t = t * (mu - (2 * k - 1) ** 2) / (x8 * k)
        a = abs(t)
        if a >= prev and k > 2:
            return P, Q, a
        prev = a
        m = k & 3
        if m == 1:
            Q += t
        elif m == 2:
            P -= t
        elif m == 3:
            Q -= t
        else:
            P += t
        if a < 1e-18:
            return P, Q, a
        k += 1
    return P, Q, 1.0


def _jy_hankel(nu, x):
    """(J_nu(x), Y_nu(x)) by Hankel expansion; None if not converged."""
    P, Q, last = _hankel_pq(nu, x)
    if last > 3e-17:
        return None
    s, c = _chi(x, nu)
    amp = _SQRT2_PI / _sqrt(x)
    return amp * (P * c - Q * s), amp * (P * s + Q * c)
_QTHR = 0.25


def _log2_bits(v):
    """ceil(log2(v)) for a positive float, clipped at 0 below."""
    if v <= 1.0:
        return 0
    return math.frexp(v)[1]


def _j_series(nu, x):
    """J_nu(x) by the power series (float first, exact-ish integers if needed)."""
    h = 0.5 * x
    z = h * h
    pre = (h ** nu) / _gamma_nus(nu, 1.0) if nu else 1.0
    nu1 = nu + 1.0
    if z < nu1:
        t = 1.0
        s = 1.0
        sabs = 1.0
        k = 1
        while True:
            t *= -z / (k * (nu + k))
            s += t
            sabs += abs(t)
            if abs(t) < 1e-18 * abs(s):
                break
            k += 1
        if sabs <= 1.25 * abs(s):
            return pre * s
    # float pass for the largest term
    t = 1.0
    tmax = 1.0
    k = 1
    while True:
        t *= z / (k * (nu + k))
        if t > tmax:
            tmax = t
        elif t < 1e-20 * tmax and k * (nu + k) > z:
            break
        k += 1
    P = 150 + _log2_bits(tmax) + _log2_bits(abs(pre))
    xn, xd = x.as_integer_ratio()
    nn, nd = nu.as_integer_ratio()
    Z = ((xn * xn) << P) // (4 * xd * xd)
    NU = (nn << P) // nd
    one = 1 << P
    thr = 1 << (P - 150 - _log2_bits(abs(pre)))
    t = one
    s = one
    k = 1
    kk = one + NU
    z2 = Z * 2
    while True:
        t = -(t * Z) // (k * kk)
        s += t
        if -thr < t < thr and k * kk > z2:
            break
        k += 1
        kk += one
    return pre * (s / one)


def _j_asym(nu, x):
    n = int(nu)
    mu = nu - n
    P, Q, last = _hankel_pq(mu, x)
    if last > 3e-17:
        return None
    s, c = _chi(x, mu)
    amp = _SQRT2_PI / _sqrt(x)
    j0 = amp * (P * c - Q * s)
    if n == 0:
        return j0
    P, Q, last = _hankel_pq(mu + 1.0, x)
    if last > 3e-17:
        return None
    j1 = amp * (P * s + Q * c)   # cos(chi1)=sin chi0, sin(chi1)=-cos chi0
    # J = amp (P cos chi1 - Q sin chi1) = amp (P s + Q c)
    f = 2.0 / x
    for i in range(1, n):
        j0, j1 = j1, (2.0 * (mu + i)) / x * j1 - j0
    return j1


def besselj_real(nu, x):
    if x >= 20.0 and x >= 1.1 * nu + 5.0:
        r = _j_asym(nu, x)
        if r is not None:
            q = abs(r) * _sqrt(x) * 1.2533141373155003   # |J| / amplitude
            if q > _QTHR:
                return r
            db = -_floor(math.log2(q + 1e-17)) if q > 1e-17 else 57
            r2 = _j_asym_int(nu, x, 110 + db)
            if r2 is not None:
                return r2
    return _j_series(nu, x)


def _sincos_fixed(r, W):
    """sin, cos of fixed point r (scale 2^W), |r| < 0.8."""
    one = 1 << W
    r1 = r >> 5
    r2 = (r1 * r1) >> W
    sn = r1
    cs = one
    sk = r1
    ck = one
    i = 1
    while True:
        ck = -((ck * r2) >> W) // ((2 * i - 1) * (2 * i))
        sk = -((sk * r2) >> W) // ((2 * i) * (2 * i + 1))
        cs += ck
        sn += sk
        if -4 < ck < 4 and -4 < sk < 4:
            break
        i += 1
    for _ in range(5):
        sn, cs = (sn * cs) >> (W - 1), (cs * cs - sn * sn) >> W
    return sn, cs


def _hankel_fixed(M4, X, W):
    """P, Q in fixed point or None."""
    one = 1 << W
    T = one
    P = one
    Q = 0
    k = 1
    prev = 1 << (W + 4)
    while k < 400:
        T = (T * (M4 - (((2 * k - 1) ** 2) << W))) // (8 * k * X)
        a = T if T >= 0 else -T
        if a > prev and k > 2:
            return None
        prev = a
        m = k & 3
        if m == 1:
            Q += T
        elif m == 2:
            P -= T
        elif m == 3:
            Q -= T
        else:
            P += T
        if a < 8:
            return P, Q
        k += 1
    return None


def _j_asym_int(nu, x, W):
    n = int(nu)
    mu = nu - n
    xn, xd = x.as_integer_ratio()
    mn, md = mu.as_integer_ratio()
    one = 1 << W
    PI = _PI1024 >> (1024 - W)
    X = (xn << W) // xd
    MU = (mn << W) // md
    M4 = ((4 * mn * mn) << W) // (md * md)
    chi = X - (((2 * MU + one) >> 2) * PI >> W)
    hp = PI >> 1
    qp = PI >> 2
    q, r = divmod(chi + qp, hp)
    r -= qp
    s, c = _sincos_fixed(r, W)
    q &= 3
    if q == 1:
        s, c = c, -s
    elif q == 2:
        s, c = -s, -c
    elif q == 3:
        s, c = -c, s
    pq = _hankel_fixed(M4, X, W)
    if pq is None:
        return None
    P, Q = pq
    A2 = (2 << (2 * W)) // ((PI * X) >> W)
    amp = _isqrt(A2 << W)
    j0 = (amp * ((P * c - Q * s) >> W)) >> W
    if n == 0:
        return j0 / one
    pq = _hankel_fixed(M4 + 8 * MU + (4 << W), X, W)
    if pq is None:
        return None
    P, Q = pq
    j1 = (amp * ((P * s + Q * c) >> W)) >> W
    cc = 2 * MU + (2 << W)
    two = 2 << W
    for i in range(1, n):
        j0, j1 = j1, ((j1 * cc) // X) - j0
        cc += two
    return j1 / one


_HALFSQRTPI = 0.886226925452758


def _h_series(nu, x):
    """Struve H_nu(x) by its power series."""
    h = 0.5 * x
    z = h * h
    g = _gamma_nus(nu, 1.5)
    pre = (h * (h ** nu) if nu else h) / (_HALFSQRTPI * g)
    if z < 2.0:
        t = 1.0
        s = 1.0
        sabs = 1.0
        k = 1
        while True:
            t *= -z / ((k + 0.5) * (nu + k + 0.5))
            s += t
            sabs += abs(t)
            if abs(t) < 1e-18 * abs(s):
                break
            k += 1
        if sabs <= 1.25 * abs(s):
            return pre * s
    t = 1.0
    tmax = 1.0
    k = 1
    while True:
        t *= z / ((k + 0.5) * (nu + k + 0.5))
        if t > tmax:
            tmax = t
        elif t < 1e-20 * tmax and (k + 0.5) * (nu + k + 0.5) > z:
            break
        k += 1
    bp = _log2_bits(abs(pre))
    P = 150 + _log2_bits(tmax) + bp
    xn, xd = x.as_integer_ratio()
    nn, nd = nu.as_integer_ratio()
    Z = ((xn * xn) << P) // (4 * xd * xd)
    NU = (nn << P) // nd
    one = 1 << P
    thr = 1 << (P - 150 - bp)
    t = one
    s = one
    k = 1
    kk = NU + one + (one >> 1)
    z2 = Z * 4
    while True:
        t = -(t * Z * 2) // ((2 * k + 1) * kk)
        s += t
        if -thr < t < thr and (2 * k + 1) * kk > z2:
            break
        k += 1
        kk += one
    return pre * (s / one)


def struveh_real(nu, x):
    if x >= 20.0:
        P, Q, last = _hankel_pq(nu, x)
        if last <= 3e-17:
            s, c = _chi(x, nu)
            y = _SQRT2_PI / _sqrt(x) * (P * s + Q * c)
            lag = _LAG12 if x >= 24.0 else _LAG16
            p = nu - 0.5
            ix2 = 1.0 / (x * x)
            acc = 0.0
            for u, w in lag:
                acc += w * (1.0 + u * u * ix2) ** p
            h = 0.5 * x
            r = 2.0 * (h ** nu) / (_SQRTPI * _gamma_nus(nu, 0.5)) * acc / x
            return y + r
    return _h_series(nu, x)


_PI = 3.141592653589793


def _besselk_pos(nu, x):
    nl = int(nu + 0.5)
    mu = nu - nl
    if x <= 2.0:
        m2 = mu * mu
        rg = _RG
        # even / odd parts of 1/Gamma(1+z)
        # explicit Horner on mu^2
        ev = 0.0
        for i in range(24, -1, -2):
            ev = ev * m2 + rg[i]
        od = 0.0
        for i in range(23, 0, -2):
            od = od * m2 + rg[i]        # sum_{odd k} c_k mu^(k-1)
        gam2 = ev
        gam1 = -od
        gampl = ev + mu * od
        gammi = ev - mu * od
        x2 = 0.5 * x
        pimu = _PI * mu
        fact = 1.0 if abs(pimu) < 1e-300 else pimu / _sin(pimu)
        d = -_log(x2)
        e = mu * d
        if abs(e) < 1e-300:
            fact2 = 1.0
            ch = 1.0
        else:
            ex = _exp(e)
            ch = 0.5 * (ex + 1.0 / ex)
            fact2 = 0.5 * (ex - 1.0 / ex) / e
            if abs(e) < 0.1:
                fact2 = math.sinh(e) / e
                ch = math.cosh(e)
        ff = fact * (gam1 * ch + gam2 * fact2 * d)
        s = ff
        ee = _exp(e)
        p = 0.5 * ee / gampl
        q = 0.5 / (ee * gammi)
        c = 1.0
        dd = x2 * x2
        s1 = p
        i = 1
        while True:
            ff = (i * ff + p + q) / (i * i - m2)
            c *= dd / i
            p /= (i - mu)
            q /= (i + mu)
            dl = c * ff
            s += dl
            s1 += c * (p - i * ff)
            if abs(dl) < 1e-17 * abs(s):
                break
            i += 1
        rkmu = s
        rk1 = s1 * 2.0 / x
    else:
        m2 = mu * mu
        b = 2.0 * (1.0 + x)
        d = 1.0 / b
        h = delh = d
        q1 = 0.0
        q2 = 1.0
        a1 = 0.25 - m2
        q = c = a1
        a = -a1
        s = 1.0 + q * delh
        i = 2
        while i < 10000:
            a -= 2 * (i - 1)
            c = -a * c / i
            qnew = (q1 - b * q2) / a
            q1 = q2
            q2 = qnew
            q += c * qnew
            b += 2.0
            d = 1.0 / (b + a * d)
            delh = (b * d - 1.0) * delh
            h += delh
            dels = q * delh
            s += dels
            if abs(dels / s) < 1e-17:
                break
            i += 1
        h = a1 * h
        rkmu = _sqrt(_PI / (2.0 * x)) * _exp(-x) / s
        rk1 = rkmu * (mu + x + 0.5 - h) / x
    for i in range(1, nl + 1):
        rkmu, rk1 = rk1, ((2.0 * (mu + i)) / x) * rk1 + rkmu
    return rkmu


def besselk_real(nu, x):
    return _besselk_pos(nu, x)


def _hyp1f1_pos(a, b, x, flip):
    """sum (aa)_k / (b)_k z^k / k!  (z = |x|; aa = a, or b - a if flip).
    Returns the float sum, or (None, tmax, s, sabs) if there is cancellation."""
    an, ad = a.as_integer_ratio()
    bn, bd = b.as_integer_ratio()
    z = -x if flip else x
    if ad < bd:
        an *= bd // ad
        E = bd
    else:
        bn *= ad // bd
        E = ad
    if flip:
        an = bn - an
    Ak = an
    Bk = bn
    t = 1.0
    s = 1.0
    k = 0
    if an > 0:
        while k < 3000:
            k += 1
            r = (Ak / Bk) * (z / k)
            Ak += E
            Bk += E
            t *= r
            s += t
            if r < 0.5 and t < 1e-17 * s:
                break
        return s
    sabs = 1.0
    tmax = 1.0
    kmin = 2 - an / E
    while k < 3000:
        k += 1
        r = (Ak / Bk) * (z / k)
        Ak += E
        Bk += E
        t *= r
        if t == 0.0:
            break
        s += t
        at = abs(t)
        sabs += at
        if at > tmax:
            tmax = at
        if k > kmin and -0.5 < r < 0.5 and at < 1e-18 * sabs:
            break
    if sabs <= 1.25 * abs(s):
        return s
    return None, tmax, s, sabs


def _hyp1f1_int(a, b, x, flip, tmax, s_est, sabs):
    # relative accuracy goal: 2^-80 of |S|
    sm = max(abs(s_est), sabs * 3e-14)
    P = 110 + _log2_bits(tmax * 64.0 / sm)
    an, ad = a.as_integer_ratio()
    bn, bd = b.as_integer_ratio()
    zn, zd = x.as_integer_ratio()
    if flip:
        zn = -zn
        an, ad = bn * ad - an * bd, ad * bd     # b - a
    one = 1 << P
    AA = (an << P) // ad
    B = (bn << P) // bd
    X = (zn << P) // zd
    thr = 1 << (P - 100)
    t = one
    s = one
    k = 0
    Ak = AA
    Bk = B
    kmin = 2 - AA / one
    if X < 0:
        X = -X
        neg = True
    else:
        neg = False
    while True:
        k += 1
        t = (t * Ak >> P) * X // (Bk * k)
        s += t
        Ak += one
        Bk += one
        if -thr < t < thr and k > kmin and abs(Ak) * X < Bk * k * one:
            break
    return s / one


def hyp1f1_real(a, b, x):
    if x == 0.0:
        return 1.0
    flip = x < 0.0
    r = _hyp1f1_pos(a, b, x, flip)
    if r.__class__ is tuple:
        r = _hyp1f1_int(a, b, x, flip, r[1], r[2], r[3])
    if flip:
        return _exp(x) * r
    return r


def _isf(v):
    c = v.__class__
    return c is float or c is int


def install(ctx):
    """Replace a few float-context special functions by accurate versions
    (falling back to the generic code outside of the validated domain)."""
    import functools
    isfinite = math.isfinite

    def wrap(name, core, check):
        orig = getattr(ctx, name)

        @functools.wraps(orig)
        def f(*args, **kwargs):
            if not kwargs and len(args) == nargs:
                try:
                    r = check(*args)
                    if r is not None:
                        r = core(*r)
                        if r.__class__ is float and isfinite(r):
                            return r
                except Exception:
                    pass
            return orig(*args, **kwargs)
        nargs = 3 if name == 'hyp1f1' else 2
        setattr(ctx, name, f)

    def chk_j(nu, x):
        if _isf(nu) and _isf(x):
            nu = float(nu)
            x = float(x)
            if -1e-200 < nu < 0.0:
                nu = 0.0
            if 0.0 <= nu <= 100.0 and 1e-3 <= x <= 400.0:
                return nu, x

    def chk_k(nu, x):
        if _isf(nu) and _isf(x):
            nu = abs(float(nu))
            x = float(x)
            if nu <= 60.0 and 1e-3 <= x <= 300.0:
                return nu, x

    def chk_h(nu, x):
        if _isf(nu) and _isf(x):
            nu = float(nu)
            x = float(x)
            if -1e-200 < nu < 0.0:
                nu = 0.0
            if 0.0 <= nu <= 6.0 and 1e-3 <= x <= 120.0:
                return nu, x

    def chk_f(a, b, x):
        if _isf(a) and _isf(b) and _isf(x):
            a = float(a)
            b = float(b)
            x = float(x)
            if -40.0 <= a <= 40.0 and 0.25 <= b <= 40.0 and -100.0 <= x <= 100.0:
                return a, b, x

    wrap('besselj', besselj_real, chk_j)
    wrap('besselk', besselk_real, chk_k)
    wrap('struveh', struveh_real, chk_h)
    wrap('hyp1f1', hyp1f1_real, chk_f)
