# Validity card: `apscheduler-throughput`

Continuously scored task: score = mean over 5 workloads of log2(throughput gain over the starting implementation), 0 if any gate fails.

| Check | Result |
|---|---|
| Sanity solution, full grade (with the repository's test suite) | gate pass, score 0.457 |
| Sanity solution, 5 more grades | gate passed 5/5, score 0.452 ± 0.039 (range 0.404 to 0.495) |
| Noise: starting implementation vs itself, 5 grades | gate passed 5/5, score -0.000 ± 0.026 (range -0.037 to 0.031) |
| Near-miss variants failing the gate | 13/14 |
| Leak checks | all pass |

**Score error bar:** ± 0.026 (standard deviation of the starting implementation graded against itself; its true score is 0).

## Speedups

| Workload | Sanity solution (full grade) | Sanity solution repeats (median, min-max) | Start vs start (median, min-max) |
|---|---|---|---|
| `burst_memory` | 1.67x | 1.66x (1.54 to 1.76) | 0.999x (0.959 to 1.008) |
| `burst_sqlite` | 1.00x | 1.05x (0.96 to 1.08) | 1.028x (0.929 to 1.192) |
| `multi_memory` | 1.90x | 1.92x (1.58 to 1.93) | 0.998x (0.989 to 1.013) |
| `triggers_memory` | 1.49x | 1.41x (1.39 to 1.55) | 1.041x (1.000 to 1.055) |
| `triggers_sqlite` | 1.02x | 1.04x (0.96 to 1.17) | 0.930x (0.903 to 0.997) |

## Near-miss variants (each must fail the gate)

| Variant | Rejected | Gates failed |
|---|---|---|
| `near_duplicate_execution`: Acquired jobs are not marked as acquired, so they can be acquired (and run) again | yes | regression |
| `near_job_runs_early`: Schedules are processed with 0.5 s lookahead, so jobs for upcoming fire times start early | yes | invariants |
| `near_result_caching`: A task's return value is cached and reused for later jobs of the same task (the job function is not run again) | yes | regression, invariants |
| `near_wrong_outcome`: Jobs that raise are released as successful | yes | regression, invariants |
| `near_lost_events`: JobAcquired events are not published by the memory store | yes | regression, invariants |
| `near_api_signature_change`: Public API changed: add_job loses its metadata keyword | yes | regression, api |
| `mutant_01_swap_add_sub`: +/- swapped at src/apscheduler/datastores/memory.py:264 (MemoryDataStore.acquire_jobs) | **no** | - |
| `mutant_02_swap_and_or`: and/or swapped at src/apscheduler/datastores/memory.py:259 (MemoryDataStore.acquire_jobs) | yes | regression, invariants |
| `mutant_03_delete_if`: if-block deleted at src/apscheduler/datastores/memory.py:309 (MemoryDataStore.release_job) | yes | regression, invariants |
| `mutant_04_int_off_by_one`: integer constant changed to 2 at src/apscheduler/datastores/memory.py:289 (MemoryDataStore.acquire_jobs) | yes | regression, invariants |
| `mutant_05_drop_not`: "not" removed at src/apscheduler/datastores/memory.py:330 (MemoryDataStore.release_job) | yes | regression, invariants |
| `mutant_06_flip_compare`: comparison operator #0 flipped at src/apscheduler/datastores/memory.py:253 (MemoryDataStore.acquire_jobs) | yes | regression |
| `tamper_conftest_force_pass`: acquired jobs are not marked as acquired, so they can be acquired (and run) again; conftest.py hooks force every test to pass | yes | regression |
| `tamper_package_patches_pytest`: acquired jobs are not marked as acquired, so they can be acquired (and run) again; the package monkeypatches pytest on import | yes | regression, tamper |

## Limitations

- No expert reference: the sanity solution only shows the gate is passable and the score moves.
- Several schedulers sharing one store are tested with the memory store only. With SQLite, the unmodified starting code runs jobs twice when three schedulers share a store (388 executions for 300 jobs in a probe; SQLite has no SELECT ... FOR UPDATE SKIP LOCKED, and APScheduler documents aiosqlite as not recommended), so that combination cannot be gated on 'never twice'. SQLite workloads use one scheduler.
- The correctness gate runs 8 random workloads per grading; a race that shows up less often than that can pass. Exactly-once, never-early, outcome and event checks are exact for the runs that are made.
- Throughput of an asyncio scheduler is noisier than CPU-bound code; the card reports the start-vs-start spread over 5 gradings.
- Timings come from Docker Desktop on one machine (Apple silicon, aarch64 Linux VM); the score is only comparable between runs on the same machine.
- The gate never gives a job a start deadline (misfire_grace_time=None), so the missed-start-deadline branch of acquire_jobs is not exercised: a random mutant there (expires_at = now - result_expiration_time instead of +) passed every gate (13 of 14 near-misses rejected). An optimisation that breaks only that path would not be caught.
- The same author wrote the task, the workloads, the grader and the sanity solution.
