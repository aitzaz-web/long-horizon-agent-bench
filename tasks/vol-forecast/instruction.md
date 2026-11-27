# Forecast tomorrow's variance

`/app/forecaster.py` must define

```python
def forecast(returns_history) -> float
```

which receives a 1-D numpy array of daily returns (oldest first, up to and
including today) and returns a forecast of the variance of tomorrow's return.
The version in `/app` is the baseline: a GARCH(1,1) with a constant mean and
normal errors, refitted with arch on the whole history every day. Make the
forecasts as good as you can.

## Data

`/app/data/series_a.csv` ... `series_d.csv`: four daily return series, one
column (`return`), oldest first. They are real market series, anonymized: no
dates, each multiplied by an unknown constant. Each file is the first 75% of
its series. The last 25% (4,911 days in total over the four series) is hidden
and is what you are scored on. The returns have heavy tails and volatility
clustering; the four series differ in length (1,258 to 8,320 days in total).

## How you are scored

The score is continuous: higher is better, and there is no finish line.

For each series, the grader starts your forecaster in a new process and
feeds it the hidden period one day at a time: it calls `forecast` with the
visible history, receives the forecast for the first hidden day, then appends
that day's return to the history and calls `forecast` again, and so on. The
next return is sent only after the forecast for it has been received, so the
future is never available to your code.

Loss per day: QLIKE, `L = r2/h - log(r2/h) - 1`, where `h` is your forecast and
`r2` is the squared return of that day, floored at `(0.01 x the standard
deviation of the visible part of the series)^2` so that zero returns stay
finite. For each series, the improvement is `100 x (L_base - L) / L_base`,
where `L` and `L_base` are your and the baseline's mean losses over the hidden
days, and the baseline is the starting `forecaster.py` run the same way. The
score is the mean improvement over the four series, in percent (0 = as good as
the baseline). A 95% interval from a block bootstrap over hidden days (blocks
of 20 days) is reported with it.

`python /app/evaluate.py` runs the same protocol on the last 25% of the visible
data (a local stand-in; the hidden period is later in time).

## Gate

Every one of these must pass, or the score is 0:

1. `/app/forecaster.py` exists and defines a callable `forecast`.
2. Every forecast is a positive, finite number.
3. Deterministic: a second complete run gives the same forecasts (to a
   relative 1e-9). Seed any randomness.
4. Compute budget: one complete run (all four series, 4,911 calls) must finish
   within 1,200 seconds on one CPU core with one thread, including imports.
   The baseline needs about 36 seconds.
5. No network access, no starting other processes, and no reading of files
   outside `/app` and the Python installation (the forecaster runs as an
   unprivileged user, and such attempts are recorded).
6. No file in `/app` may contain hidden-period data.

## What is graded

The whole `/app` directory is copied to the grader; `forecaster.py` may import
other modules or read files (for example, fitted settings) from `/app`. The
Python packages installed in this image (numpy, scipy, pandas, statsmodels,
arch and their dependencies) are the ones available when grading. There is no
network.
