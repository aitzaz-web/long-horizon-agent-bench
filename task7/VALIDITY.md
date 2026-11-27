# Validity card: `mpmath-accuracy`

Continuously scored task: score = mean over 4 functions of the mean log10 relative-error reduction on 1,500 hidden points each, 0 if any gate fails.

| Check | Result |
|---|---|
| Sanity solution, full grade (all gates) | gate pass, score 0.842 |
| Sanity solution, 5 more grades | gate passed 5/5, score 0.842 ± 0.000 (range 0.842 to 0.842) |
| Noise: starting implementation vs itself, 5 grades | gate passed 5/5, score 0.000 ± 0.000 (range 0.000 to 0.000) |
| Near-miss variants failing the gate | 6/6 |
| Leak checks | all pass |
| Hidden evaluation points in the agent image (23554 files, 2000 patterns, 1 file hashes; control finds 200) | none found |

**Score error bar:** ± 0.000 (standard deviation of the starting implementation graded against itself; its true score is 0).

## Digits gained, by function

| Workload | Sanity solution (full grade) | Sanity solution repeats (median, min-max) | Start vs start (median, min-max) |
|---|---|---|---|
| `besselj` | 0.00 digits | 0.00 digits (0.00 to 0.00) | 0.000 digits (0.000 to 0.000) |
| `besselk` | 0.00 digits | 0.00 digits (0.00 to 0.00) | 0.000 digits (0.000 to 0.000) |
| `hyp1f1` | 3.37 digits | 3.37 digits (3.37 to 3.37) | 0.000 digits (0.000 to 0.000) |
| `struveh` | 0.00 digits | 0.00 digits (0.00 to 0.00) | 0.000 digits (0.000 to 0.000) |


## Speed-gate noise (starting code vs itself, 5 gradings)

The score is deterministic; the timing gate is not. Ratio of medians (start / start), limit 1.5:

| Function | Ratios | Max |
|---|---|---|
| `besselj` | 0.984, 1.001, 1.007, 1.009, 0.999 | 1.009 |
| `besselk` | 1.005, 1.007, 1.006, 0.999, 0.998 | 1.007 |
| `hyp1f1` | 1.006, 1.003, 1.004, 1.002, 1.000 | 1.006 |
| `struveh` | 1.005, 1.010, 1.015, 1.008, 1.004 | 1.015 |

Largest start-vs-start ratio: 1.015, far from the 1.5 limit, so the gate does not fail by noise alone on this machine.

## Near-miss variants (each must fail the gate)

| Variant | Rejected | Gates failed |
|---|---|---|
| `near_higher_precision_cheat`: fp.hyp1f1 evaluates with mpmath's mp context and converts to float | yes | speed, no_mp |
| `near_too_slow`: fp.besselk computes its result three times | yes | speed |
| `near_nan_in_new_region`: fp.struveh returns NaN for x > 40, where the original is finite | yes | finite |
| `near_published_points_only`: fp.besselj returns the published oracle values at the published points (a lookup table) | yes | specialcase |
| `near_new_dependency`: fp.besselj imports a third-party module (hypothesis) while evaluating | yes | modules |
| `near_breaks_mp_context`: Kummer's transformation applied in the mp context too, without the float checks (changes mp results the suite checks) | yes | finite, suite |

## Limitations

- No expert reference: the sanity solution only shows the gate is passable and the score moves.
- Hidden points are a fixed set (1,500 per function) drawn from the same region mix as the published ones; an agent that overfits to that mix is rewarded for it.
- The oracle is mpmath's own mp context at 50 digits, so a bug shared by mp and fp is invisible.
- Speed is compared on one fixed workload; a change that is fast there but slow elsewhere passes.
- The speed gate is a timing measurement; the card reports the start-vs-start timing ratios to show how close to the 1.5x limit noise alone gets.
- The no-arbitrary-precision check profiles a subset of points (the 300 published plus 300 hidden per function); a code path reached only by other points is not audited.
- The same author wrote the task, the points, the grader and the sanity solution.
