"""Next-day variance forecaster.

Defines forecast(returns_history) -> float using a scale-invariant ensemble of
five complementary volatility model families weighted by causal walk-forward QLIKE.
"""

import os
import sys
from pathlib import Path

for _var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_var, "1")

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from vol_engine import AdaptiveVolatilityForecaster

_ENGINE = AdaptiveVolatilityForecaster(refit_every=20, meta_every=200, meta_reg=0.08)


def forecast(returns_history) -> float:
    return _ENGINE.forecast(returns_history)
