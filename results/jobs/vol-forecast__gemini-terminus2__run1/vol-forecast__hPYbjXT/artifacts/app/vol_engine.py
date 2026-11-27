"""Multi-family volatility forecasting engine for next-day QLIKE variance prediction.

Combines five structurally distinct, scale-invariant volatility model families:
  1. AdditiveHAR_Trend: Non-negative multi-horizon semivariance + robust abs-return HAR
     modulated by standardized multi-day directional trends and signed shocks.
  2. StructuredLogHAR: Prior-regularized log-linear multi-horizon semivariance HAR
     jointly estimating Student-t tail heaviness (nu) + directional leverage.
  3. MultGARCHTrend: Two-component 2-lag 2-wing Student-t Asymmetric GARCH with
     rational GAS shock saturation + multiplicative residual trend/curvature factor.
  4. MultTARCHTrend: Two-component 2-lag 2-wing absolute-return (power=1) TARCH
     with Student-t MLE + multiplicative residual trend/curvature factor.
  5. FullHistRobustGARCH: Parsimonious full-history Student-t Asymmetric GARCH
     providing low-variance anchoring on stationary heavy-tailed series.

Model weights are adapted per series via strictly causal internal walk-forward
QLIKE cross-validation on past history, shrunk toward a diverse prior.
"""

import math
import numpy as np
from scipy.optimize import minimize
from scipy.signal import lfilter
from scipy.special import gammaln, digamma

# Pure-Python fallback matching _fast_vol bit-for-bit
class _PyFastVol:
    @staticmethod
    def filter_asym_comp_garch(r, mu, omega, a1p, a1n, a2p, a2n, beta, q_weight, q_rho, winsor_z, init_var):
        n = len(r)
        out_h = np.empty(n, dtype=np.float64)
        cur_h = init_var; cur_q = init_var
        e1 = 0.0; s1 = init_var
        cap2 = winsor_z * winsor_z
        for t in range(n):
            out_h[t] = cur_h
            e2 = e1; s2 = s1
            e1 = r[t] - mu
            raw2 = e1 * e1
            if winsor_z > 0.0:
                s1 = raw2 * (1.0 + 1.5 / (cap2 + 1e-12)) / (1.0 + raw2 / (cap2 * cur_h + 1e-30))
            else:
                s1 = raw2
            cur_q = min(1e5 * init_var, max(1e-10 * init_var, (1.0 - q_rho) * s1 + q_rho * cur_q))
            u1 = (a1p if e1 >= 0.0 else a1n) * s1
            u2 = ((a2p if e2 >= 0.0 else a2n) * s2) if t >= 1 else (0.5 * (a2p + a2n) * init_var)
            base = omega * ((1.0 - q_weight) + q_weight * cur_q)
            cur_h = min(1e5 * init_var, max(1e-10 * init_var, base + u1 + u2 + beta * cur_h))
        return out_h, cur_h

    @classmethod
    def obj_asym_comp_garch(cls, r, r2_tgt, w, mu, omega, a1p, a1n, a2p, a2n, beta, q_weight, q_rho, winsor_z, init_var, nu, burn, loss_mode):
        h, _ = cls.filter_asym_comp_garch(r, mu, omega, a1p, a1n, a2p, a2n, beta, q_weight, q_rho, winsor_z, init_var)
        wt = w[burn:]
        if loss_mode == 1:
            x = r2_tgt[burn:] / h[burn:]
            return float(np.dot(wt, x - np.log(x) - 1.0) / (np.sum(wt) + 1e-30))
        c_term = float(gammaln(0.5 * (nu + 1.0)) - gammaln(0.5 * nu) - 0.5 * math.log(math.pi * (nu - 2.0)))
        e2 = (r[burn:] - mu) ** 2
        nll = -c_term + 0.5 * np.log(h[burn:]) + 0.5 * (nu + 1.0) * np.log1p(e2 / ((nu - 2.0) * h[burn:]))
        return float(np.dot(wt, nll) / (np.sum(wt) + 1e-30))

    @staticmethod
    def filter_asym_tarch(r, mu, omega, a1p, a1n, a2p, a2n, beta, power, q_weight, q_rho, winsor_z, init_var):
        n = len(r)
        out_h = np.empty(n, dtype=np.float64)
        init_sig = init_var ** (0.5 * power)
        cur_sig = init_sig; cur_q = init_sig; cur_h = init_var
        e1 = 0.0; m1 = init_sig
        for t in range(n):
            out_h[t] = cur_h
            e2 = e1; m2 = m1
            e1 = r[t] - mu
            ae = abs(e1)
            if winsor_z > 0.0:
                cap_abs = winsor_z * math.sqrt(cur_h + 1e-30)
                ae = ae / math.sqrt(1.0 + (ae * ae) / (cap_abs * cap_abs + 1e-30))
            m1 = ae if power == 1.0 else (ae * ae if power == 2.0 else (ae + 1e-15) ** power)
            cur_q = min(1e4 * init_sig, max(1e-8 * init_sig, (1.0 - q_rho) * m1 + q_rho * cur_q))
            u1 = (a1p if e1 >= 0.0 else a1n) * m1
            u2 = ((a2p if e2 >= 0.0 else a2n) * m2) if t >= 1 else (0.5 * (a2p + a2n) * init_sig)
            base = omega * ((1.0 - q_weight) + q_weight * cur_q)
            cur_sig = min(1e4 * init_sig, max(1e-8 * init_sig, base + u1 + u2 + beta * cur_sig))
            cur_h = (cur_sig * cur_sig) if power == 1.0 else (cur_sig if power == 2.0 else cur_sig ** (2.0 / power))
        return out_h, cur_h

    @classmethod
    def obj_asym_tarch(cls, r, r2_tgt, w, mu, omega, a1p, a1n, a2p, a2n, beta, power, q_weight, q_rho, winsor_z, init_var, nu, burn, loss_mode):
        h, _ = cls.filter_asym_tarch(r, mu, omega, a1p, a1n, a2p, a2n, beta, power, q_weight, q_rho, winsor_z, init_var)
        wt = w[burn:]
        if loss_mode == 1:
            x = r2_tgt[burn:] / h[burn:]
            return float(np.dot(wt, x - np.log(x) - 1.0) / (np.sum(wt) + 1e-30))
        c_term = float(gammaln(0.5 * (nu + 1.0)) - gammaln(0.5 * nu) - 0.5 * math.log(math.pi * (nu - 2.0)))
        e2 = (r[burn:] - mu) ** 2
        nll = -c_term + 0.5 * np.log(h[burn:]) + 0.5 * (nu + 1.0) * np.log1p(e2 / ((nu - 2.0) * h[burn:]))
        return float(np.dot(wt, nll) / (np.sum(wt) + 1e-30))

try:
    import _fast_vol as fast_vol
except ImportError:
    fast_vol = _PyFastVol()


def make_time_weights(n, half_life):
    if half_life is None or half_life <= 0:
        return np.ones(n, dtype=np.float64)
    lam = math.log(2.0) / half_life
    return np.exp(lam * (np.arange(n, dtype=np.float64) - (n - 1)))


def _cache_key(z_fit):
    n = len(z_fit)
    # Scale-invariant key on normalized series
    return (n, round(float(z_fit[0]), 9), round(float(z_fit[-1]), 9), round(float(np.dot(z_fit, z_fit)), 6))


class RecursiveAsymModel:
    """Normalized-input recursive Student-t Asymmetric GARCH / TARCH model."""

    def __init__(self, family='garch', asym=True, lag2=True, min_alpha=0.008,
                 winsor_z=4.5, comp=True, q_rho=0.988, power=1.0,
                 cal_mode='none', half_life=1300, reg_asym=3.0, refit_every=20):
        self.family = family
        self.asym = asym
        self.lag2 = lag2
        self.min_alpha = min_alpha
        self.winsor_z = winsor_z
        self.comp = comp
        self.q_rho = q_rho
        self.power = power
        self.cal_mode = cal_mode
        self.half_life = half_life
        self.reg_asym = reg_asym
        self.refit_every = refit_every
        self._cache = {}

    def fit_norm(self, z):
        n = len(z)
        z = np.ascontiguousarray(z, dtype=np.float64)
        w = make_time_weights(n, self.half_life)
        n_eff = float(np.sum(w))
        mu = 0.5 * (float(np.median(z)) + float(np.average(z, weights=w)))
        z2_tgt = np.ascontiguousarray(np.maximum(z * z, 1e-4), dtype=np.float64)
        burn = min(25, max(2, n // 10))
        init_var = float(np.mean(z[:max(20, min(100, n))] ** 2))
        if init_var <= 1e-8:
            init_var = 1.0

        asym = self.asym; lag2 = self.lag2; comp = self.comp
        mina = self.min_alpha; reg_a = self.reg_asym / max(100.0, n_eff)
        wz = self.winsor_z; q_rho = self.q_rho

        x0 = [0.04, 0.06]
        bnds = [(1e-5, 1.5), (mina, 0.6)]
        if asym:
            x0.append(0.09); bnds.append((mina, 0.6))
        if lag2:
            x0.append(0.03); bnds.append((0.0, 0.5))
            if asym:
                x0.append(0.04); bnds.append((0.0, 0.5))
        x0.append(0.85); bnds.append((0.05, 0.995))
        if comp:
            x0.append(0.5); bnds.append((0.0, 1.0))
        x0.append(7.0); bnds.append((2.6, 35.0))

        def unpack(x):
            idx = 0
            om = x[idx]; idx += 1
            a1p = x[idx]; idx += 1
            a1n = x[idx] if asym else a1p
            if asym: idx += 1
            if lag2:
                a2p = x[idx]; idx += 1
                a2n = x[idx] if asym else a2p
                if asym: idx += 1
            else:
                a2p = 0.0; a2n = 0.0
            beta = x[idx]; idx += 1
            qw = x[idx] if comp else 0.0
            if comp: idx += 1
            nu = x[idx]
            return om, a1p, a1n, a2p, a2n, beta, qw, nu

        def obj(x):
            om, a1p, a1n, a2p, a2n, beta, qw, nu = unpack(x)
            pers = 0.5 * (a1p + a1n + a2p + a2n) + beta
            pen = 0.0
            if self.family == 'garch' and pers > 0.998:
                pen += 50.0 * (pers - 0.998) ** 2
            if asym and reg_a > 0:
                pen += reg_a * ((a1p - a1n) ** 2 + (a2p - a2n) ** 2)
            if lag2:
                pen += (0.8 / max(100.0, n_eff)) * (a2p ** 2 + a2n ** 2)
            if self.family == 'garch':
                val = fast_vol.obj_asym_comp_garch(z, z2_tgt, w, mu, om, a1p, a1n, a2p, a2n, beta, qw, q_rho, wz, init_var, nu, burn, 2)
            else:
                val = fast_vol.obj_asym_tarch(z, z2_tgt, w, mu, om, a1p, a1n, a2p, a2n, beta, self.power, qw, q_rho, wz, init_var, nu, burn, 2)
            return val + pen

        res = minimize(obj, x0, method='L-BFGS-B', bounds=bnds, options={'maxiter': 90, 'ftol': 1e-8})
        om, a1p, a1n, a2p, a2n, beta, qw, nu = unpack(res.x)
        h_in, _ = self.filter_norm(z, (mu, om, a1p, a1n, a2p, a2n, beta, qw, nu, init_var, 1.0))
        c_cal = 1.0
        if self.cal_mode == 'shrunk':
            wb = w[burn:] / np.sum(w[burn:])
            raw_c = float(np.dot(wb, np.minimum(z2_tgt[burn:] / h_in[burn:], 25.0)))
            full_c = float(np.dot(wb, z2_tgt[burn:] / h_in[burn:]))
            c_cal = max(0.80, min(1.25, 0.25 + 0.40 * raw_c + 0.35 * full_c))
        return (mu, om, a1p, a1n, a2p, a2n, beta, qw, nu, init_var, c_cal)

    def filter_norm(self, z, params):
        mu, om, a1p, a1n, a2p, a2n, beta, qw, nu, init_var, c_cal = params
        z = np.ascontiguousarray(z, dtype=np.float64)
        if self.family == 'garch':
            h_in, h_next = fast_vol.filter_asym_comp_garch(z, mu, om, a1p, a1n, a2p, a2n, beta, qw, self.q_rho, self.winsor_z, init_var)
        else:
            h_in, h_next = fast_vol.filter_asym_tarch(z, mu, om, a1p, a1n, a2p, a2n, beta, self.power, qw, self.q_rho, self.winsor_z, init_var)
        return h_in * c_cal, float(h_next * c_cal)

    def predict_block_norm(self, z_sub, b0):
        p = self.fit_norm(z_sub[:b0])
        h_in, _ = self.filter_norm(z_sub, p)
        return h_in[b0:]

    def forecast_norm(self, z_fit, z_full):
        key = _cache_key(z_fit)
        if key not in self._cache:
            if len(self._cache) > 64:
                self._cache.clear()
            self._cache[key] = self.fit_norm(z_fit)
        _, h_next = self.filter_norm(z_full, self._cache[key])
        return h_next


class MultVolTrendModel:
    """Two-stage recursive GARCH/TARCH + multiplicative directional trend & shock curvature."""

    def __init__(self, family='garch', power=1.0, winsor_z=4.5, half_life=1300, reg_mult=12.0, refit_every=20):
        self.base = RecursiveAsymModel(
            family=family, power=power, winsor_z=winsor_z, comp=True,
            cal_mode='none', half_life=half_life, refit_every=refit_every
        )
        self.half_life = half_life
        self.reg_mult = reg_mult
        self._cache = {}

    @staticmethod
    def _build_exog(z, mu, h_base):
        n = len(z)
        e = z - mu
        u = e / np.sqrt(h_base + 1e-8)
        u_win = u / np.sqrt(1.0 + (u * u) / 25.0)
        cols = [np.ones(n + 1)]
        for hl in (4.0, 16.0):
            a = 1.0 - math.exp(-math.log(2.0) / hl)
            rm, _ = lfilter([a], [1.0, -(1.0 - a)], u_win, zi=[0.0])
            fr = np.zeros(n + 1); fr[1:] = np.clip(rm * math.sqrt(hl), -3.5, 3.5)
            cols.append(fr)
        s1 = np.zeros(n + 1); s1[1:] = u_win
        s2 = np.zeros(n + 1); s2[2:] = u_win[:-1]
        a1 = np.zeros(n + 1); a1[1:] = np.abs(u_win) - 0.78
        cols.extend([s1, s2, a1])
        return np.column_stack(cols)

    def fit_norm(self, z):
        g_params = self.base.fit_norm(z)
        mu = g_params[0]; nu = g_params[8]
        h_in, _ = self.base.filter_norm(z, g_params)
        Z_all = self._build_exog(z, mu, h_in)
        n = len(z)
        burn = min(25, max(2, n // 10))
        w_raw = make_time_weights(n, self.half_life)
        n_eff = float(np.sum(w_raw))
        wb = w_raw[burn:]; wb /= np.sum(wb)
        Z = Z_all[burn:n]
        log_hg = np.log(h_in[burn:] + 1e-30)
        y_qlike = np.maximum(z[burn:] ** 2, 1e-4)
        e2 = (z[burn:] - mu) ** 2
        num2 = nu - 2.0; nup1 = nu + 1.0
        reg_v = np.array([0.05, 1.0, 1.2, 1.5, 1.5, 1.5]) * (self.reg_mult / max(80.0, n_eff))

        def obj_grad(gam):
            eta = np.clip(log_hg + Z @ gam, -10.0, 8.0)
            h = np.exp(eta)
            frac = e2 / (num2 * h + e2)
            t_loss = 0.5 * eta + 0.5 * nup1 * np.log1p(e2 / (num2 * h))
            t_grad = 0.5 * (1.0 - nup1 * frac)
            yh = y_qlike / h
            q_loss = yh + eta
            q_grad = 1.0 - yh
            cl = 0.70 * t_loss + 0.30 * q_loss
            cg = 0.70 * t_grad + 0.30 * q_grad
            loss = float(np.dot(wb, cl)) + 0.5 * float(np.dot(reg_v, gam * gam))
            grad = Z.T @ (wb * cg) + reg_v * gam
            return loss, grad

        res = minimize(obj_grad, np.zeros(Z.shape[1]), jac=True, method='L-BFGS-B',
                       bounds=[(-1.0, 1.0)] + [(-0.5, 0.5)] * (Z.shape[1] - 1), options={'maxiter': 80, 'ftol': 1e-9})
        return (g_params, res.x)

    def predict_block_norm(self, z_sub, b0):
        g_params, gam = self.fit_norm(z_sub[:b0])
        h_in, _ = self.base.filter_norm(z_sub, g_params)
        Z_all = self._build_exog(z_sub, g_params[0], h_in)
        mult = np.exp(np.clip(Z_all[b0:len(z_sub)] @ gam, -1.5, 1.5))
        return h_in[b0:] * mult

    def forecast_norm(self, z_fit, z_full):
        key = _cache_key(z_fit)
        if key not in self._cache:
            if len(self._cache) > 64:
                self._cache.clear()
            self._cache[key] = self.fit_norm(z_fit)
        g_params, gam = self._cache[key]
        h_in, h_next = self.base.filter_norm(z_full, g_params)
        Z_all = self._build_exog(z_full, g_params[0], h_in)
        mult = math.exp(float(np.clip(np.dot(Z_all[-1], gam), -1.5, 1.5)))
        return float(h_next * mult)


class StructuredLogHARModel:
    """Orthogonalized Multi-Horizon Semivariance + Directional Leverage Log-HAR with joint Student-t nu."""

    def __init__(self, half_lives=(1.5, 4.5, 14.0, 45.0, 160.0), fit_hl=1400, reg=8.0, hyb_qlike=0.25):
        self.half_lives = half_lives
        self.fit_hl = fit_hl
        self.reg = reg
        self.hyb_qlike = hyb_qlike
        self._cache = {}

    def _build_features(self, z, mu):
        n = len(z)
        e = z - mu
        e2_cap = (e * e) * (1.0 + 1.5 / 30.0) / (1.0 + (e * e) / 30.0)
        ep2 = np.where(e >= 0.0, e2_cap, 0.0)
        en2 = np.where(e < 0.0, e2_cap, 0.0)
        e_win = e / np.sqrt(1.0 + (e * e) / 36.0)
        eabs = np.abs(e_win) * 1.26

        L_cols = []
        v_tot_mid = None; v_abs_mid = None; v_slow = None
        for i, hl in enumerate(self.half_lives):
            a = 1.0 - math.exp(-math.log(2.0) / hl)
            vt, _ = lfilter([a], [1.0, -(1.0 - a)], e2_cap, zi=[1.0 * (1.0 - a)])
            va, _ = lfilter([a], [1.0, -(1.0 - a)], eabs, zi=[1.0 * (1.0 - a)])
            ft = np.empty(n + 1); ft[0] = 1.0; ft[1:] = vt
            fa = np.empty(n + 1); fa[0] = 1.0; fa[1:] = va * va
            L_cols.append(np.log(0.5 * ft + 0.5 * fa + 0.03))
            if i == 1:
                v_tot_mid = ft; v_abs_mid = fa
            if i == 2:
                v_slow = 0.5 * ft + 0.5 * fa

        asym_cols = []
        for hl in (1.8, 6.5):
            a = 1.0 - math.exp(-math.log(2.0) / hl)
            vp, _ = lfilter([a], [1.0, -(1.0 - a)], ep2, zi=[0.5 * (1.0 - a)])
            vn, _ = lfilter([a], [1.0, -(1.0 - a)], en2, zi=[0.5 * (1.0 - a)])
            fp = np.empty(n + 1); fp[0] = 0.5; fp[1:] = vp
            fn = np.empty(n + 1); fn[0] = 0.5; fn[1:] = vn
            asym_cols.append(np.log((fn + 0.15) / (fp + 0.15)))

        trend_cols = []
        local_sd = np.sqrt(v_slow + 0.10)
        for hl in (4.0, 16.0):
            a = 1.0 - math.exp(-math.log(2.0) / hl)
            rm, _ = lfilter([a], [1.0, -(1.0 - a)], e_win, zi=[0.0])
            fr = np.zeros(n + 1); fr[1:] = rm
            trend_cols.append(np.clip((fr * math.sqrt(hl)) / local_sd, -3.5, 3.5))

        rob_ratio = np.log((v_abs_mid + 0.15) / (v_tot_mid + 0.15))
        l2 = np.zeros(n + 1)
        l2[2:] = np.log((e2_cap[:-1] + 0.15) / (v_tot_mid[1:-1] + 0.15))
        s1 = np.zeros(n + 1); s1[1:] = np.clip(e_win / local_sd[:-1], -3.5, 3.5)
        s2 = np.zeros(n + 1); s2[2:] = np.clip(e_win[:-1] / local_sd[:-2], -3.5, 3.5)
        return np.column_stack([np.ones(n + 1)] + L_cols + asym_cols + trend_cols + [rob_ratio, l2, s1, s2])

    def fit_norm(self, z):
        n = len(z)
        w_raw = make_time_weights(n, self.fit_hl)
        n_eff = float(np.sum(w_raw))
        mu = 0.5 * (float(np.median(z)) + float(np.average(z, weights=w_raw)))
        X_all = self._build_features(z, mu)
        burn = min(25, max(2, n // 10))
        X = X_all[burn:n]
        wb = w_raw[burn:]; wb /= np.sum(wb)
        y_qlike = np.maximum(z[burn:] ** 2, 1e-4)
        e2 = (z[burn:] - mu) ** 2

        prior = np.array([0.0, 0.30, 0.35, 0.08, 0.02, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0])
        rvec = np.array([0.1, 1.0, 1.0, 1.5, 2.5, 4.0, 1.8, 1.8, 2.5, 2.5, 2.0, 1.8, 2.5, 2.5])
        reg_vec = rvec * (self.reg / max(80.0, n_eff))
        bnds = [
            (-2.0, 2.0), (-0.7, 1.2), (0.0, 1.5), (0.0, 1.0), (0.0, 0.8), (0.0, 0.8),
            (-0.8, 0.8), (-0.8, 0.8), (-0.5, 0.5), (-0.5, 0.5), (-0.8, 0.8), (-0.4, 0.6),
            (-0.5, 0.5), (-0.5, 0.5), (2.6, 35.0)
        ]
        p_dim = len(prior)
        hq = self.hyb_qlike; ht = 1.0 - hq
        x0 = np.concatenate([prior, [7.0]])

        def obj_grad(params):
            beta = params[:p_dim]; nu = float(params[p_dim])
            num2 = nu - 2.0; nup1 = nu + 1.0
            eta = np.clip(X @ beta, -10.0, 8.0)
            h = np.exp(eta)
            c_term = gammaln(0.5 * nup1) - gammaln(0.5 * nu) - 0.5 * math.log(math.pi * num2)
            u = e2 / (num2 * h)
            log1pu = np.log1p(u)
            frac = e2 / (num2 * h + e2)
            t_loss = -c_term + 0.5 * eta + 0.5 * nup1 * log1pu
            t_grad_eta = 0.5 * (1.0 - nup1 * frac)
            yh = y_qlike / h
            comb_loss = ht * t_loss + hq * (yh + eta)
            comb_grad = ht * t_grad_eta + hq * (1.0 - yh)
            diff = beta - prior
            loss = float(np.dot(wb, comb_loss)) + 0.5 * float(np.dot(reg_vec, diff * diff))
            grad_b = X.T @ (wb * comb_grad) + reg_vec * diff
            if beta[1] + beta[2] < 0.05:
                d = (beta[1] + beta[2]) - 0.05
                loss += 10.0 * d * d; grad_b[1] += 20.0 * d; grad_b[2] += 20.0 * d
            dc_dnu = 0.5 * digamma(0.5 * nup1) - 0.5 * digamma(0.5 * nu) - 0.5 / num2
            dt_dnu = -dc_dnu + 0.5 * log1pu - 0.5 * (nup1 / num2) * frac
            g_nu = ht * float(np.dot(wb, dt_dnu)) + (0.01 / max(80.0, n_eff)) * (nu - 8.0)
            loss += 0.5 * (0.01 / max(80.0, n_eff)) * ((nu - 8.0) ** 2)
            return loss, np.concatenate([grad_b, [g_nu]])

        res = minimize(obj_grad, x0, jac=True, method='L-BFGS-B', bounds=bnds, options={'maxiter': 100, 'ftol': 1e-9})
        beta_hat = res.x[:p_dim]
        h_in = np.exp(np.clip(X @ beta_hat, -10.0, 8.0))
        raw_c = float(np.dot(wb, np.minimum(y_qlike / h_in, 25.0)))
        full_c = float(np.dot(wb, y_qlike / h_in))
        c_cal = max(0.82, min(1.22, 0.25 + 0.40 * raw_c + 0.35 * full_c))
        return (mu, beta_hat, c_cal)

    def predict_block_norm(self, z_sub, b0):
        mu, beta, c_cal = self.fit_norm(z_sub[:b0])
        X_all = self._build_features(z_sub, mu)
        return np.exp(np.clip(X_all[b0:len(z_sub)] @ beta, -10.0, 8.0)) * c_cal

    def forecast_norm(self, z_fit, z_full):
        key = _cache_key(z_fit)
        if key not in self._cache:
            if len(self._cache) > 64:
                self._cache.clear()
            self._cache[key] = self.fit_norm(z_fit)
        mu, beta, c_cal = self._cache[key]
        X_all = self._build_features(z_full, mu)
        return float(math.exp(float(np.clip(np.dot(X_all[-1], beta), -10.0, 8.0))) * c_cal)


class AdditiveHARModel:
    """Non-negative Additive Multi-Horizon Semivariance + Abs-Return HAR with Multiplicative Trend."""

    def __init__(self, half_lives=(1.5, 4.5, 14.0, 45.0, 160.0), fit_hl=1400, reg=6.0, nu=7.0):
        self.half_lives = half_lives
        self.fit_hl = fit_hl
        self.reg = reg
        self.nu = nu
        self._cache = {}

    def _build_mats(self, z, mu):
        n = len(z)
        e = z - mu
        e2_cap = (e * e) * (1.0 + 1.5 / 30.0) / (1.0 + (e * e) / 30.0)
        ep2 = np.where(e >= 0.0, e2_cap, 0.0)
        en2 = np.where(e < 0.0, e2_cap, 0.0)
        e_win = e / np.sqrt(1.0 + (e * e) / 36.0)
        eabs = np.abs(e_win) * 1.26

        V_cols = [np.ones(n + 1)]
        v_slow = None
        for i, hl in enumerate(self.half_lives):
            a = 1.0 - math.exp(-math.log(2.0) / hl)
            if hl <= 15.0:
                vp, _ = lfilter([a], [1.0, -(1.0 - a)], ep2, zi=[0.5 * (1.0 - a)])
                vn, _ = lfilter([a], [1.0, -(1.0 - a)], en2, zi=[0.5 * (1.0 - a)])
                fp = np.empty(n + 1); fp[0] = 0.5; fp[1:] = vp
                fn = np.empty(n + 1); fn[0] = 0.5; fn[1:] = vn
                V_cols.extend([fp, fn])
            else:
                vt, _ = lfilter([a], [1.0, -(1.0 - a)], e2_cap, zi=[1.0 * (1.0 - a)])
                ft = np.empty(n + 1); ft[0] = 1.0; ft[1:] = vt
                V_cols.append(ft)
            va, _ = lfilter([a], [1.0, -(1.0 - a)], eabs, zi=[1.0 * (1.0 - a)])
            fa = np.empty(n + 1); fa[0] = 1.0; fa[1:] = va * va
            V_cols.append(fa)
            if i == 2:
                v_slow = fa

        local_sd = np.sqrt(v_slow + 0.15)
        T_cols = []
        for hl in (4.0, 16.0):
            a = 1.0 - math.exp(-math.log(2.0) / hl)
            rm, _ = lfilter([a], [1.0, -(1.0 - a)], e_win, zi=[0.0])
            fr = np.zeros(n + 1); fr[1:] = np.clip((rm * math.sqrt(hl)) / local_sd[1:], -3.5, 3.5)
            T_cols.append(fr)
        s1 = np.zeros(n + 1); s1[1:] = np.clip(e_win / local_sd[:-1], -3.5, 3.5)
        s2 = np.zeros(n + 1); s2[2:] = np.clip(e_win[:-1] / local_sd[:-2], -3.5, 3.5)
        T_cols.extend([s1, s2])
        return np.column_stack(V_cols), np.column_stack(T_cols)

    def fit_norm(self, z):
        n = len(z)
        w_raw = make_time_weights(n, self.fit_hl)
        n_eff = float(np.sum(w_raw))
        mu = 0.5 * (float(np.median(z)) + float(np.average(z, weights=w_raw)))
        V_all, T_all = self._build_mats(z, mu)
        burn = min(25, max(2, n // 10))
        V = V_all[burn:n]; T = T_all[burn:n]
        wb = w_raw[burn:]; wb /= np.sum(wb)
        y_qlike = np.maximum(z[burn:] ** 2, 1e-4)
        e2 = (z[burn:] - mu) ** 2

        nv = V.shape[1]; nt = T.shape[1]
        w0_v = np.full(nv, 0.05); w0_v[0] = 0.10
        x0 = np.concatenate([w0_v, np.zeros(nt)])
        bnds = [(0.01, 1.5)] + [(0.0, 1.5)] * (nv - 1) + [(-0.5, 0.5)] * nt
        reg_c = self.reg / max(80.0, n_eff)
        num2 = self.nu - 2.0; nup1 = self.nu + 1.0

        def obj_grad(p):
            wv = p[:nv]; gt = p[nv:]
            hb = V @ wv
            lt = np.clip(T @ gt, -1.5, 1.5)
            h = hb * np.exp(lt)
            eta = np.log(h)
            frac = e2 / (num2 * h + e2)
            t_loss = 0.5 * eta + 0.5 * nup1 * np.log1p(e2 / (num2 * h))
            t_grad_eta = 0.5 * (1.0 - nup1 * frac)
            yh = y_qlike / h
            cl = 0.70 * t_loss + 0.30 * (yh + eta)
            cg_eta = 0.70 * t_grad_eta + 0.30 * (1.0 - yh)
            dv = wv - w0_v
            loss = float(np.dot(wb, cl)) + 0.5 * reg_c * (float(np.dot(dv, dv)) + 2.0 * float(np.dot(gt, gt)))
            g_wv = V.T @ (wb * cg_eta / hb) + reg_c * dv
            g_gt = T.T @ (wb * cg_eta) + 2.0 * reg_c * gt
            return loss, np.concatenate([g_wv, g_gt])

        res = minimize(obj_grad, x0, jac=True, method='L-BFGS-B', bounds=bnds, options={'maxiter': 100, 'ftol': 1e-9})
        return (mu, res.x[:nv], res.x[nv:])

    def predict_block_norm(self, z_sub, b0):
        mu, wv, gt = self.fit_norm(z_sub[:b0])
        V_all, T_all = self._build_mats(z_sub, mu)
        return (V_all[b0:len(z_sub)] @ wv) * np.exp(np.clip(T_all[b0:len(z_sub)] @ gt, -1.5, 1.5))

    def forecast_norm(self, z_fit, z_full):
        key = _cache_key(z_fit)
        if key not in self._cache:
            if len(self._cache) > 64:
                self._cache.clear()
            self._cache[key] = self.fit_norm(z_fit)
        mu, wv, gt = self._cache[key]
        V_all, T_all = self._build_mats(z_full, mu)
        hb = float(np.dot(V_all[-1], wv))
        mult = math.exp(float(np.clip(np.dot(T_all[-1], gt), -1.5, 1.5)))
        return float(hb * mult)


class AdaptiveVolatilityForecaster:
    """Exact scale-invariant multi-family volatility forecaster."""

    def __init__(self, refit_every=20, meta_every=200, meta_reg=0.08):
        self.refit_every = refit_every
        self.meta_every = meta_every
        self.meta_reg = meta_reg
        self.models = [
            AdditiveHARModel(fit_hl=1400, reg=6.0, nu=7.0),
            StructuredLogHARModel(fit_hl=1400, reg=8.0, hyb_qlike=0.25),
            MultVolTrendModel(family='garch', winsor_z=4.5, half_life=1300, reg_mult=12.0, refit_every=refit_every),
            MultVolTrendModel(family='tarch', power=1.0, winsor_z=4.5, half_life=1300, reg_mult=12.0, refit_every=refit_every),
            RecursiveAsymModel(family='garch', asym=True, lag2=False, winsor_z=6.0, comp=False,
                               cal_mode='shrunk', half_life=None, refit_every=refit_every),
        ]
        self.w_prior = np.array([0.33, 0.23, 0.26, 0.12, 0.06], dtype=np.float64)
        self._meta_cache = {}

    def _compute_meta_weights(self, z_meta):
        n = len(z_meta)
        if n < 300:
            return self.w_prior
        splits = [int(n * a) for a in (0.40, 0.55, 0.70, 0.85, 1.00)]
        M = len(self.models)
        n_oos = splits[-1] - splits[0]
        H = np.empty((M, n_oos), dtype=np.float64)
        pos = 0
        for k in range(len(splits) - 1):
            b0, b1 = splits[k], splits[k + 1]
            z_sub = z_meta[:b1]
            # Normalize each sub-block by its own causal std(z_sub[:b0]) so sub-fits see unit scale
            s_sub = float(np.std(z_sub[:b0], ddof=1))
            if s_sub <= 0.0:
                return self.w_prior
            z_sub_n = z_sub / s_sub
            v_sub = s_sub * s_sub
            for m_idx, mdl in enumerate(self.models):
                pred_b = mdl.predict_block_norm(z_sub_n, b0) * v_sub
                H[m_idx, pos:pos + (b1 - b0)] = np.maximum(pred_b, 1e-10)
            pos += (b1 - b0)

        z_oos = z_meta[splits[0]:splits[-1]]
        fl = (0.01 * float(np.std(z_meta[:splits[0]], ddof=1))) ** 2
        y = np.maximum(z_oos * z_oos, max(fl, 1e-10))
        w_time = make_time_weights(n_oos, 1200)
        w_time /= np.sum(w_time)
        eff_reg = self.meta_reg * (800.0 / max(200.0, float(n_oos)))
        logH = np.log(H)
        wp = self.w_prior

        def obj(w):
            w = w / np.sum(w)
            h = 0.65 * (w @ H) + 0.35 * np.exp(w @ logH)
            ql = float(np.dot(w_time, y / h + np.log(h)))
            return ql + eff_reg * float(np.sum((w - wp) ** 2))

        res = minimize(obj, wp.copy(), method='SLSQP', bounds=[(0.0, 0.70)] * M, options={'maxiter': 60, 'ftol': 1e-8})
        w_hat = np.clip(res.x, 0.0, 1.0)
        s_w = float(np.sum(w_hat))
        return (w_hat / s_w) if s_w > 0.0 else wp

    def forecast(self, returns_history) -> float:
        r = np.asarray(returns_history, dtype=np.float64).ravel()
        n = len(r)
        if n == 0:
            return 1e-6
        # Replace any non-finite entries defensively with 0
        if not np.all(np.isfinite(r)):
            r = np.where(np.isfinite(r), r, 0.0)
        if n == 1:
            v = float(r[0] * r[0])
            return v if v > 0.0 else 1e-6
        if n < 50:
            # Clean exponentially weighted + sample variance blend for very short histories
            s2 = float(np.var(r, ddof=1))
            if s2 <= 0.0:
                m2 = float(np.mean(r * r))
                return m2 if m2 > 0.0 else 1e-8
            w = make_time_weights(n, max(5.0, 0.4 * n))
            w /= np.sum(w)
            mu = float(np.dot(w, r))
            ew = float(np.dot(w, (r - mu) ** 2))
            return max(1e-12 * s2, 0.5 * s2 + 0.5 * ew)

        K = self.refit_every
        t_fit = (n // K) * K if n >= 100 else n
        r_fit = r[:t_fit]
        scale = float(np.std(r_fit, ddof=1))
        if scale <= 0.0:
            scale_all = float(np.std(r, ddof=1))
            if scale_all <= 0.0:
                m2 = float(np.mean(r * r))
                return m2 if m2 > 0.0 else 1e-8
            return scale_all * scale_all

        z_fit = r_fit / scale
        z_full = r / scale

        if n >= 320 and self.meta_every > 0:
            t_meta = (n // self.meta_every) * self.meta_every
            r_meta = r[:t_meta]
            s_meta = float(np.std(r_meta, ddof=1))
            if s_meta > 0.0:
                z_meta = r_meta / s_meta
                mkey = _cache_key(z_meta)
                if mkey not in self._meta_cache:
                    if len(self._meta_cache) > 16:
                        self._meta_cache.clear()
                    self._meta_cache[mkey] = self._compute_meta_weights(z_meta)
                w = self._meta_cache[mkey]
            else:
                w = self.w_prior
        else:
            w = self.w_prior

        preds_norm = np.empty(len(self.models), dtype=np.float64)
        for i, mdl in enumerate(self.models):
            p_val = mdl.forecast_norm(z_fit, z_full)
            if not (math.isfinite(p_val) and p_val > 1e-10):
                p_val = 1.0
            preds_norm[i] = p_val

        h_norm = 0.65 * float(np.dot(w, preds_norm)) + 0.35 * math.exp(float(np.dot(w, np.log(preds_norm))))
        out = float(h_norm * scale * scale)
        if not (math.isfinite(out) and out > 0.0):
            out = float(scale * scale)
        return out
