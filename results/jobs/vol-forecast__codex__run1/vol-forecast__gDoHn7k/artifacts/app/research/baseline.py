"""Next-day variance forecaster (starting version: the GARCH(1,1) baseline).

The grader calls forecast(returns_history) once per hidden day, with every
return up to and including the previous day, and scores the result against the
next day's squared return (QLIKE). See /app/README.md.
"""

import numpy as np
from arch import arch_model


def forecast(returns_history):
    r = np.asarray(returns_history, dtype=float)
    res = arch_model(r, mean="Constant", vol="GARCH", p=1, q=1, dist="normal",
                     rescale=False).fit(disp="off", show_warning=False)
    return float(res.forecast(horizon=1, reindex=False).variance.values[-1, 0])
