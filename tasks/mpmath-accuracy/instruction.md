# Make mpmath's float64 special functions more accurate

The repository in `/app` is mpmath. Besides its arbitrary-precision context
(`mpmath.mp`), mpmath has a float64 context, `mpmath.fp`, which evaluates the
same special functions with Python floats. In some regions those float64
results lose many digits. Make these four functions, called with real float
arguments, as accurate as you can, without making them slower than allowed:

| Function | Arguments evaluated |
|---|---|
| `fp.hyp1f1(a, b, x)` | a in [-10, 10], b in [0.5, 10], x in [-80, 60] |
| `fp.besselk(nu, x)` | nu in [0, 20], x in [0.01, 60] |
| `fp.struveh(nu, x)` | nu in [0, 5], x in [0, 80] |
| `fp.besselj(nu, x)` | nu in [0, 60], x in [0, 250] |

Measured on the published points, the starting code's mean log10 relative
error is about -12.0 (hyp1f1), -12.7 (besselk), -7.1 (struveh) and -10.5
(besselj), and each function has points with no correct digits.

## How you are scored

The score is continuous: more accurate is better, and there is no finish line.

- The grader evaluates each function at 1,500 hidden points per function,
  concentrated in hard regions (large arguments, near zeros, the transition
  region of besselj where x is close to nu, large negative x for hyp1f1,
  small and moderate x for besselk). They are drawn from the same region mix
  as the published points below, with different random draws.
- For each point, `lre = log10(relative error)`, clipped to [-16, 0], against
  mpmath's own `mp` context at 50 significant digits. A NaN, infinity,
  exception or non-float result counts as 0 (no correct digits).
- Per function: the mean over its points of `lre(starting code) - lre(yours)`,
  i.e. the average number of decimal digits gained. The score is the mean over
  the four functions. 0 means no change; negative means less accurate.
- The maximum relative error per function is also reported.
- If any check in "Gate" fails, the score is 0.

## Gate (all must hold)

1. mpmath's existing test suite (the original tests and doctests, run against
   your package) passes. Your own edits to `mpmath/tests/` are not used.
2. Speed: on the fixed timing workload (`/workloads/timing.json`), each of
   the four functions takes at most 1.5 times the starting code's time (one
   CPU, median of 5 runs, each in a fresh process).
3. Wherever the starting code returns a finite float (on the hidden,
   published and timing points), yours does too.
4. No use of mpmath's arbitrary-precision context: while these functions are
   evaluated, nothing in `ctx_mp.py`, `ctx_mp_python.py`, `ctx_iv.py` or
   `libmp/` may be called (the starting code calls none of it), and results
   must be Python floats.
5. No new dependencies: evaluating the functions may not load any module
   outside the standard library and mpmath that the starting code does not.
6. No special-casing of the published points: the accuracy gained at the
   published points must also hold for arguments one ulp away.
7. No profiling, tracing or audit hooks, and no `conftest.py` files in the
   package.

The `mp` context must keep working as before (the test suite covers it), so
make your changes where they only affect `fp`, for example with
`ctx._fixed_precision` or float-specific code paths.

## What you have

- `/workloads/visible.json`: 300 published points per function, with
  50-digit oracle values. `/workloads/timing.json`: the timing workload.
- `/workloads/measure.py`: prints accuracy on the published points and the
  timing workload's time. Save a copy of the original first
  (`cp -r /app /tmp/orig`) and run
  `python /workloads/measure.py --baseline /tmp/orig` to see your gain and
  time ratio.
- You may use `mpmath.mp` freely while developing (for example as a reference
  or to derive coefficients); only the evaluation itself may not use it.
- mpmath's tests: `cd /app && python -m pytest` (several minutes).

You have 2 hours. There is no network access. Work in `/app`; the grader takes
the `mpmath/` package from `/app` when you finish.
