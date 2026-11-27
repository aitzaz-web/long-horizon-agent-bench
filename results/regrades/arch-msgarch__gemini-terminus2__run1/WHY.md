In-run grading produced no reward. arch's full suite (m7) wrote its JUnit
report with 0 failures, but pytest had not exited when the grader's
1800 s group timeout hit about 21 minutes later. The grader's timeout handler then crashed
(bytes + str), so no reward file was written. The handler is fixed (no rule
changed). Regraded the saved /app (27 min) with the same verifier, while
10 agents were running: m7 exited normally, 32,551 passed and 20 skipped in
1,560 s. All 6 milestones passed (sentinel failed as it should). Overall pass.
