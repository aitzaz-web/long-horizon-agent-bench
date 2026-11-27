# Decisions made while building `mpmath-accuracy` (task7, unattended)

1. **Pinned commit.** mpmath master at 0738cf5 (latest at build time, committed
   that day), GitHub archive, sha256-checked, no .git. Version string set
   with `SETUPTOOLS_SCM_PRETEND_VERSION=1.4.0.dev0` (setuptools_scm needs git).
   Test dependencies pinned: pytest 8.4.1, pytest-timeout 2.4.0, pexpect 4.9.0,
   ipython 9.19.1, hypothesis 6.170.17. No gmpy2 (`MPMATH_NOGMPY=1` in grading).
2. **Choosing the functions: measured first.** 150 random real points each,
   fp vs mp at 50 digits (log10 relative error: median / 90th percentile /
   worst):
   zeta -15.7/-14.9/-14.3, zeta on the critical line -13.7/-12.9/-12.0,
   polylog(2) -15.8/-15.5/-14.8, polylog(3) -15.8/-15.5/-15.0,
   besselj -14.5/-12.0/-8.5, bessely -17/-17/-17, besselk -15.6/-5.9/0,
   hyp1f1 -14.7/0/0, hyp2f1 -15.4/-14.6/-14.0, ellipf -15.7/-14.3/-12.4,
   airyai -14.5/-12.9/-5.0, e1 -15.5/-14.9/-14.4, ei -15.4/-14.7/-14.3,
   digamma -15.9/-15.0/-12.5, lambertw -17/-15.8/-15.7, struveh -7.3/0/0,
   expint (probe broken, excluded). zeta and polylog, suggested in the spec,
   are already within a digit or two of float64 precision on real arguments,
   so they would make a weak task. Chosen: **hyp1f1, besselk, struveh,
   besselj**, which are clearly inaccurate in identifiable regions and have no
   equivalent in Python's math module. Regions found:
   hyp1f1 at large negative x (cancellation; relative error up to 1e8 at
   x = -60), besselk at small and moderate x (1e-7..1e-9), struveh at large x
   (relative error up to 1e6 at x = 55), besselj near x = nu and near zeros
   (1e-9..1e-10).
3. **Real arguments only**, float in, float out, in documented ranges. Complex
   arguments are out of scope (kept the task to one well-defined problem).
4. **Points**: hidden 1,500 per function (grader only), published 300 per
   function with oracle values, timing workload 200 per function (published),
   all drawn from the same region mix with different seeds
   (`build/make_points.py`). "Near zeros" is done for besselj (relative
   offsets 1e-12..1e-4 from j(nu, k)); hyp1f1, besselk and struveh points
   concentrate on their large-error regions instead (finding zeros of
   1F1 and H_nu robustly was not worth it here). Points whose true value is
   outside 1e-300..1e300 are redrawn.
5. **Score definition**: lre = log10(relative error) clipped to [-16, 0] (16
   digits is the float64 limit; 0 = no correct digits, so a wildly wrong
   finite value and a NaN count the same). Per function, mean over hidden
   points of lre(original) - lre(candidate); score = mean over the four
   functions. The original is evaluated at grading time from a pristine copy.
   Max relative error per function is reported, not scored.
6. **Gate "existing test suite"** runs mpmath's original tests and doctests
   (pyproject's `--doctest-modules --doctest-glob='*.rst'` over mpmath/ and
   docs/) against the candidate package, with a sentinel test that must fail.
   Checked first that no doctest prints a full-precision fp value of the four
   functions (it would break when accuracy improves): only exact trivial
   checks such as `fp.hyper([0],[0],x) == 1` exist.
7. **Gate "no arbitrary-precision context"**: the starting fp code makes zero
   calls into ctx_mp.py, ctx_mp_python.py, ctx_iv.py or libmp/ for these four
   functions (profiled on 200 points each), so the gate is "zero such calls",
   checked with sys.setprofile on the 300 published plus 300 hidden points per
   function, plus "results are floats". Profiling hooks are banned in the
   package (tamper gate) so the check cannot be switched off.
8. **Gate "1.5x slower"**: per function, timing workload repeated to ~0.4 s,
   original and candidate alternating in fresh processes, 5 each, pinned to
   one random CPU, ratio of medians.
9. **Gate "no new dependencies"**: modules loaded while evaluating, outside
   the standard library and mpmath, that the original does not load.
10. **Special-casing check** (spec near-miss "accuracy gained only at the
    published sample points"): the improvement at the published points minus
    the improvement one ulp away (last argument nudged up and down, oracle
    recomputed with mp) must be at most 1 digit per function.
11. **No expert reference** (as requested). Sanity solution: Kummer's
    transformation 1F1(a;b;x) = e^x 1F1(b-a;b;-x) for real x < 0 in the fp
    context only.
12. **Agent time limit 2 hours** (spec), medium reasoning effort (see the
    cross-task DECISIONS.md for the per-agent mapping).
13. **Fix after the first test grade: the suite gate copies `demo/`.** The
    unmodified start failed 4 tests in test_demos.py, which run the scripts
    in the repository's demo/ folder; the grader had not copied it.
14. **Fix after the first validity pass: the point sets are disjoint.**
    Clipping x at 0.01 in besselk's "near x = nu" region produced the same
    point (nu = 0.5, x = 0.01) twice in the hidden set and twice in the
    published set. The generator now redraws instead of clipping, and
    rejects any point already in one of the three sets. Verified: no overlap
    between hidden, published and timing points, and no repeats. Every
    validity check was rerun on the new points.
15. **Validity gradings may skip the suite** (`LHB_SKIP_REGRESSION`, used
    only by the validity tooling for near-miss and repeat gradings, never by
    a real grading). The one near-miss that only the suite can reject
    (`breaks_mp_context`) is graded with the suite.
