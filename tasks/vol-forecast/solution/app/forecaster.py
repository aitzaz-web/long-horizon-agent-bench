"""Sanity solution (not an expert reference): GJR-GARCH(1,1,1) with Student's t
errors, refitted every day like the baseline."""

import numpy as np
from arch import arch_model


def forecast(returns_history):
    r = np.asarray(returns_history, dtype=float)
    res = arch_model(r, mean="Constant", vol="GARCH", p=1, o=1, q=1, dist="t",
                     rescale=False).fit(disp="off", show_warning=False)
    return float(res.forecast(horizon=1, reindex=False).variance.values[-1, 0])
