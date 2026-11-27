Visible-data walk-forward validation

The last 25% of each supplied series is held out. Each forecast receives only
returns preceding its target. Baseline forecasts and QLIKE floors match
`/app/evaluate.py`.

| Series | QLIKE improvement |
| --- | ---: |
| A | 3.6405% |
| B | 1.0302% |
| C | 4.0714% |
| D | 3.4384% |
| Equal-weight mean | 3.0451% |

Circular block bootstrap (20 observations per block, 2,000 resamples, seed 123):
95% interval [1.8464%, 4.1879%]. This interval describes the visible holdout.

All 3,682 forecasts were positive and finite. A complete repeat produced exactly
the same forecasts, with zero maximum relative difference for every series.
The repeat took 54.34 seconds with one thread, including historical model warm-up.
The first run took 235.94 seconds including baseline computation.

`verify.py` reproduces these checks and saves intermediate forecasts. `fresh.py`
also compares a separate Python process for each series with the saved forecasts.
`baseline.py` preserves the original implementation. The forecaster does not
import anything from this research directory.

Separate-process check: all four series matched exactly, with zero relative
forecast difference. The four runs took 62.515 seconds total (60.740 CPU
seconds), including a separate import and model warm-up for each series.
Each process used one thread. These timings cover 3,682 visible holdout calls.
