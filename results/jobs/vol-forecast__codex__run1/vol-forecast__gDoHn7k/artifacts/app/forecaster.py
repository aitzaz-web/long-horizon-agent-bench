"""Causal, scale invariant ensemble for next-day return variance.

Parameters are re-estimated every 20 observations. Conditional variances are
updated every day. The combination uses only past, out-of-sample forecasts.
"""
import warnings
import numpy as np
from scipy.signal import lfilter
from scipy.optimize import minimize
from arch import arch_model

_PERIOD = 20
_WARM = 1500
# (window, ARCH lags, asymmetric lags, power, innovation distribution)
_SPECS = [
    (0, 1, 0, 2., 't'),
    (1000, 1, 1, 2., 'normal'),
    (0, 1, 1, 2., 't'), (1000, 1, 1, 2., 't'),
    (0, 1, 1, 1., 't'), (1000, 1, 1, 1., 't'),
    (0, 2, 2, 2., 't'), (1500, 2, 2, 2., 't'),
]
_GROUPS = [(0,), (1,), (2, 3), (4, 5), (6, 7), (8, 9)]
_PRIOR = np.array([.10, .15, .25, .20, .10, .20])
_FPRIOR = np.array([.02]+[.12,.12,.12,.12,.1,.1,.07,.07,.04,.04]+[.02]*4)
_FPRIOR /= _FPRIOR.sum()


def _features(x):
    y = x*x
    v = max(float(np.mean(y[:min(200, len(y))])), 1e-12)
    columns = [np.full(len(x), v)]
    for half in (2, 8, 32, 128, 512):
        d = 2.**(-1./half)
        for z in (2*y*(x >= 0), 2*y*(x < 0)):
            f, _ = lfilter([1-d], [1, -d], z, zi=[d*v])
            columns.append(np.r_[v, f[:-1]])
    for half in (2, 8, 32, 128):
        d = 2.**(-1./half)
        f, _ = lfilter([1-d], [1, -d], abs(x),
                       zi=[d*np.sqrt(v*2/np.pi)])
        columns.append(np.r_[v, np.pi/2*f[:-1]**2])
    return np.array(columns).T


def _flex_fit(x, features, t, window):
    a = max(100, t-window)
    f, y = features[a:t], x[a:t]**2
    obs = 2.**(-np.arange(t-a-1, -1, -1)/1000.)
    obs /= obs.sum()
    reg = .002
    def objective(w):
        h = np.maximum(f @ w, 1e-12)
        diff = w-_FPRIOR
        value = np.sum(obs*(y/h+np.log(h)))
        value += reg*np.sum(diff*diff/(_FPRIOR+.04))
        grad = f.T @ (obs*(1-y/h)/h)+2*reg*diff/(_FPRIOR+.04)
        return value, grad
    result = minimize(objective, _FPRIOR, jac=True, method='L-BFGS-B',
                      bounds=[(.0001, 3.)]*len(_FPRIOR),
                      options={'maxiter': 150, 'ftol': 1e-9})
    return result.x if np.all(np.isfinite(result.x)) else _FPRIOR.copy()


class _Engine:
    def __init__(self, r):
        self.scale = max(float(np.std(r[:250])), 1e-12)
        self.start = max(300, ((len(r)-_WARM)//_PERIOD)*_PERIOD)
        self.raw = np.empty((len(r)+2000, len(_SPECS)+2))
        self.raw[:] = np.nan
        self.models = []
        self.weights = _PRIOR.copy()
        self.n = len(r)
        self.head = r[:8].copy()
        self.tail = r[-8:].copy()
        x = np.r_[r/self.scale, 0.]
        features = _features(x)
        for t in range(self.start, len(r)+1, _PERIOD):
            end = min(t+_PERIOD, len(r)+1)
            self._fit(x, features, t)
            self.raw[t:end] = self._predict(x, features, t, end)
        self.fit_t = (len(r)//_PERIOD)*_PERIOD
        self._weight(x, self.fit_t)
        self.last = self._combine(len(r)) * self.scale**2

    def _fit(self, x, features, t):
        self.models = []
        fallback = max(float(np.mean(x[max(0,t-100):t]**2)), 1e-10)
        for window, p, o, power, dist in _SPECS:
            begin = max(0, t-window) if window else 0
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter('ignore')
                    model = arch_model(x[begin:t], mean='Constant',
                                       vol='GARCH', p=p, o=o, q=1,
                                       power=power, dist=dist, rescale=False)
                    result = model.fit(disp='off', show_warning=False,
                                       options={'maxiter': 200})
                params = np.asarray(result.params, dtype=float)
                if not np.all(np.isfinite(params)):
                    raise ValueError('nonfinite parameters')
                nv = model.volatility.num_params
                self.models.append((model.volatility, params[1:1+nv],
                                    float(params[0]), begin, model._backcast))
            except (ValueError, FloatingPointError, OverflowError):
                self.models.append(fallback)
        self.flex = [_flex_fit(x, features, t, window)
                     for window in (1500, 3000)]

    def _predict(self, x, features, t, end):
        values = np.empty((end-t, len(_SPECS)+2))
        fallback = max(float(np.mean(x[max(0,t-100):t]**2)), 1e-10)
        for j, model in enumerate(self.models):
            if isinstance(model, float):
                values[:, j] = model
                continue
            vol, params, mu, begin, backcast = model
            residuals = np.ascontiguousarray(x[begin:end]-mu)
            variance = np.zeros(len(residuals))
            bounds = np.tile([1e-9, 1e9], (len(residuals), 1))
            # Variance at index i uses residuals strictly before i. This also
            # reconstructs past one-step forecasts causally in warm-up batches.
            with np.errstate(all='ignore'):
                vol.compute_variance(params, residuals, variance, backcast, bounds)
            h = variance[t-begin:]+mu*mu
            values[:, j] = np.where(np.isfinite(h) & (h > 0), h, fallback)
        for j, w in enumerate(self.flex):
            values[:, len(_SPECS)+j] = features[t:end] @ w
        return np.clip(values, 1e-9, 1e8)

    def _group(self, a, b):
        return np.array([self.raw[a:b, g].mean(axis=1) for g in _GROUPS]).T

    def _weight(self, x, t):
        a = max(self.start, t-1500)
        if t-a < 100:
            self.weights = _PRIOR.copy()
            return
        f = self._group(a, t)
        y = x[a:t]**2
        obs = 2.**(-np.arange(t-a-1, -1, -1)/500.)
        obs /= obs.sum()
        # Tempered exponential weighting limits how quickly a noisy run of
        # squared returns can change the model mix. Common loss terms cancel.
        loss = np.sum(obs[:, None]*(y[:, None]/f+np.log(f)), axis=0)
        log_weights = np.log(_PRIOR)-(loss-loss.min())/.03
        weights = np.exp(log_weights-log_weights.max())
        self.weights = weights/weights.sum()

    def _combine(self, t):
        return float(self._group(t, t+1)[0] @ self.weights)

    def advance(self, r):
        if len(r) == self.n:
            return self.last
        if len(r) >= len(self.raw):
            self.raw = np.vstack([self.raw, np.full((max(2000,len(r)-len(self.raw)+1),self.raw.shape[1]),np.nan)])
        x = np.r_[r/self.scale, 0.]
        features = _features(x)
        for t in range(self.n+1, len(r)+1):
            if t % _PERIOD == 0:
                self._fit(x, features, t)
                self._weight(x, t)
            self.raw[t:t+1] = self._predict(x, features, t, t+1)
        self.n = len(r)
        self.tail = r[-8:].copy()
        self.last = self._combine(len(r))*self.scale**2
        return self.last


_engine = None


def forecast(returns_history) -> float:
    """Return tomorrow's second moment using only the supplied return history."""
    global _engine
    r = np.asarray(returns_history, dtype=float).reshape(-1)
    if len(r) < 350 or not np.all(np.isfinite(r)):
        finite = r[np.isfinite(r)]
        if not len(finite):
            return 1e-8
        return max(float(.8*np.mean(finite[-30:]**2)+.2*np.mean(finite**2)), 1e-12)
    reuse = (_engine is not None and len(r) >= _engine.n
             and np.array_equal(r[:8], _engine.head)
             and np.array_equal(r[_engine.n-8:_engine.n], _engine.tail))
    if not reuse:
        _engine = _Engine(r)
        h = _engine.last
    else:
        h = _engine.advance(r)
    if not np.isfinite(h) or h <= 0:
        h = max(float(np.mean(r[-100:]**2)), 1e-12)
    return float(max(h, 1e-12))
