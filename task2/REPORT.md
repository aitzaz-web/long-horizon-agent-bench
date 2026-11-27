# Report: `tasks/arch-msgarch-perf` (optimization task)


One run each, reasoning effort **high** for both, set explicitly (confirmed in
trial.log: Claude Code `--effort high`, Codex `model_reasoning_effort=high`).
Agent time limit 3 h. The two runs were launched in parallel on the same machine
(each grader pins its timing to a different random CPU).

## Result

| | Claude Code (claude-sonnet-5.5) | Codex (gpt-6.1-sol) | Reference (mine) |
|---|---|---|---|
| Gate | **pass** | **pass** | pass 5/5 |
| Score (mean log2 speedup) | **5.63** (regrade: 5.40) | **4.65** (regrade: 4.59) | 3.74 ± 0.06 |
| Geometric-mean speedup | 49x | 25x | 13x |
| Fraction of reference | 3.69 (regrade 3.15) | 1.88 (regrade 1.80) | 1 |
| Agent time | 98.8 min (ended by an API error, see below) | 10.5 min (stopped on its own) | |
| Cost | $13.52 | $0.78 | |
| Fit rule on 200 fresh k=3 datasets | **2 failures** (1%) | 0 failures | 0 / 232 |

Score error bar (starting implementation graded against itself 5 times):
−0.015 ± 0.013. The differences between the three rows are far outside it.
The regrade column is a second grading of the same final code, without arch's
suite. It shows how much a single grading varies, mostly in Claude's fit
workloads, whose number of optimizer restarts depends on the data.

### Per-workload speedups (official grading; regrade in parentheses)

| Workload | Claude Code | Codex | Reference (median of 5) |
|---|---|---|---|
| loglik_k2_normal | 38.7x (37.7) | 26.9x (25.4) | 14.5x |
| loglik_k2_skewstudent | 31.1x (33.0) | 26.4x (23.8) | 12.5x |
| loglik_k3_normal | 55.4x (56.5) | 40.9x (37.1) | 17.2x |
| loglik_k3_skewstudent | 47.7x (48.5) | 32.8x (33.5) | 15.1x |
| fit_k2_normal | 75.6x (56.0) | 18.6x (18.4) | 10.8x |
| fit_k2_skewstudent | 24.7x (28.1) | 13.9x (14.2) | 8.9x |
| fit_k3_normal | 102.6x (35.4) | 32.1x (27.6) | 16.1x |
| fit_k3_skewstudent | 58.8x (52.9) | 20.2x (21.2) | 13.6x |

Both agents beat my reference on every workload. Codex's speedups come from a
faster likelihood alone. Claude is ahead on the likelihood too, and further
ahead on fit().

## What to check first

1. **Claude's gate pass is probabilistic.** Its `fit()` is a new optimizer
   (multi-start SLSQP with an analytic gradient, then Newton polish), not the
   start's optimizer path. On 200 fresh k=3 datasets from the benchmark design
   it fell below the start's log-likelihood by more than 1e-6 on 2, both
   SkewStudent (seeds 1019 and 1051; by 0.22 and 3.46). It also improved on the
   start by more than 1e-6 on 100 of the 200. A grading checks 5 k=3
   SkewStudent fits, so a re-grade fails the gate roughly 10% of the time.
   Both gradings so far passed. This is the failure mode I hit with the same
   design in my reference (DECISIONS 13). The grader is right to reject it:
   the instruction states the rule per fit. Whether it should count as a
   "pass" is your call; as scored, it does. Data: `results/work/perf/cc_S3a_*`
   vs `base_S3a_*`.
2. **Claude's session was cut by a network failure, not by the agent.** The
   last tool call was at +79 min. At +98:50 the CLI returned "API Error: Can't
   reach the API server (ENOTFOUND)" and Harbor recorded `UnknownApiError`.
   This is a DNS/network outage on the host, not a harness bug, so under the
   unattended rules I did not rerun (a rerun is about $14). Its work up to that
   point was complete and graded normally. The agent may have kept
   optimizing; its last steps were randomized correctness checks, all passing.
3. **The machine slept during Claude's grading.** Verifier wall time was 24 h,
   but pytest reports 21.7 min for arch's suite. The Docker VM was suspended;
   the timing clocks inside the VM don't advance during a suspend. The regrade
   (machine awake) gives the same picture: score 5.40 vs 5.63, every
   log-likelihood workload within 7%. Only the fit workloads move more, for the
   reason in the main table.

## What each agent changed (from final.diff)

**Codex** (4 files, about 230 added lines, 10.5 min):
- A new Cython module `_ms_recursions.pyx` with a **bit-exact** Hamilton filter
  (unrolled k=2 and k=3, generic k) and the Kim smoother. It replicates
  CPython 3.12's compensated `sum()` and builds with `-ffp-contract=off`. This
  is independently the same trick as my reference, found in 10 minutes.
- `fix()` runs the filter once and reuses it for the log-likelihood,
  volatility and regime inference (the start ran it three times).
- Regime variances: input checks and residual transforms done once, then
  arch's compiled `garch_recursion` per regime.
- Column-wise `np.maximum` instead of `np.max(axis=1)` for the density scaling.
- `fit()` itself is untouched. It retraces the start's SLSQP path exactly (0 of
  200 fits differ by more than 1e-6, and none improve), so it is safe by
  construction. All of its fit speedup comes from the faster likelihood.

**Claude Code** (5 files, about 1,600 added lines, 99 min):
- A new Cython module `_msgarch.pyx` (`-O3`) with a fused forward pass:
  GJR-GARCH variances, Normal and skew-t log densities in C, the filter and
  smoother in one kernel. It is not bit-exact but stays within tolerance
  (largest error 1.4e-5 of tolerance on the random battery). Other
  distributions use numpy densities and then the C filter.
- **Reverse-mode analytic gradient** (`ms_backward`) through the filter,
  densities (including digamma terms for skew-t), variance recursion and
  stationary distribution, for linear mean models (constant, zero, HARX).
- A new `fit()` path for these models: SLSQP with the analytic gradient from
  the starting values, plus one "informed" start from the data's volatility
  clusters, plus up to 6 starts perturbed by 1e-9 (fixed seed). It stops once
  2 (k=2) or 3 (k≥3) runs agree within 2e-4, then polishes with up to 4
  Newton steps. The Hessian comes from gradient differences. It falls back to
  the start's path when custom `tol` or `options` are passed.
- `fix()` and `fit()` filter once and smooth inside the same pass. There is a
  fast path for regime ordering, and the constant mean uses the sample mean
  instead of OLS for starting values.
- Everything stays correct without binaries (gate 2 passed).

Neither agent tripped the anti-cheat checks (cache ratios 1.0–1.2, no
parallelism words, no tampering).

## Reference and spec notes

- **The 1e-6 fit rule doesn't hold as a guarantee** (DECISIONS 13). A relative
  1e-15 change in the likelihood moves the start's own k=3 fit by up to ±2.7.
  I kept the number as written. Its practical effect is to reward
  bit-identical likelihoods: Codex and my reference both chose that, and
  Claude's different optimizer pays for its speed with about 1% fit failures.
- **I loosened one grader number before the agent runs** (DECISIONS 22). The
  1e-8 constraint tolerance became "no less feasible than the start's fit on
  the same data, within 1e-8", because the start's own SLSQP results violate
  the constraints by up to 1.6e-7. This is my number, not yours; the
  instruction was updated to match.
- **Reference optimizations and their speedups** (DECISIONS 16):

  | Version | Log-likelihood | Fit | Gate |
  |---|---|---|---|
  | Non-bit-exact Cython filter/smoother + analytic multi-start | 16–28x | 3.4–9.8x | fit rule failed |
  | Fused one-pass C likelihood | about 10% slower than numpy | n/a | rejected |
  | Analytic gradient, single start | n/a | 20–40x | 5/32 fit failures |
  | 9-start screening | n/a | 7.5–8.8x | 2% fit failures |
  | **Final: bit-exact filter/smoother, start's FD path + analytic polish** | 12–17x | 8–15x | 5/5 pass |

  The reference is a weak bar: both agents beat it. Codex shows the same
  bit-exact approach can go about 2x further, mainly by filtering once per
  `fix()`. That makes "fraction of reference" a measure relative to my
  effort, not to an expert ceiling.
- **Validity card** (`tasks/arch-msgarch-perf/VALIDITY.md`): 13/15 near-misses
  rejected, including all 6 you required. The 2 survivors are equivalent
  mutants. Leak checks pass. I changed the leak tool (it now reads
  `leak_public` and `leak_generic_names` from validity.toml) to remove
  name-only false positives; tests/ were not touched.
- **Same-author caveat:** I wrote the task, the grader, the reference and this
  analysis. The grader has not been checked by anyone else.

## Files

- Trials: `results/jobs/arch-msgarch-perf__claude-code__run1/`,
  `results/jobs/arch-msgarch-perf__codex__run1/` (grade.json, final.diff in
  `verifier/`); timelines in `results/work/perf/tl_claude.txt`, `tl_codex.txt`.
- Regrades: `results/work/perf/regrade_cc/`, `regrade_cx/`.
- Fit robustness check: `results/work/perf/agentfit.sh`, `cc_S3a_*.json`,
  `cx_S3a_*.json`.
- `results/runs.csv` has both rows (gate, score, fraction, per-workload speedups).
- Nothing committed.
