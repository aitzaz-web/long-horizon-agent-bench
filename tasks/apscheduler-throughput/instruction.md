# Make APScheduler fast

The repository in `/app` is APScheduler 4 (the async-first master branch).
Make the scheduler process as many jobs per second as possible, without
breaking any of its guarantees.

## How you are scored

The score is continuous: faster is better, and there is no finish line.

- For each of the 5 workloads below, the throughput is jobs completed per
  second; the gain is the median throughput of yours divided by the median
  throughput of the starting implementation (the code you were given).
- The score is the mean over the 5 workloads of log2(gain). 0 means no
  change; 1 means twice the throughput on average (geometric mean).
- If any check in "Gate" fails, the score is 0.

### Workloads (exact)

Each workload runs `AsyncScheduler` instances (asyncio) that share one data
store instance and one `LocalEventBroker`, with `cleanup_interval=None`. The job
function is an `async def` that records `current_job` and returns a string. The
timer starts once the schedulers have started, covers adding every job and
schedule, and stops when the last expected `JobReleased` event arrives.

| Workload | Store | Schedulers | Work |
|---|---|---|---|
| `burst_memory` | `MemoryDataStore` | 1 | 2,000 `add_job` jobs |
| `burst_sqlite` | `SQLAlchemyDataStore` on a new SQLite file (`sqlite+aiosqlite`) | 1 | 300 `add_job` jobs |
| `triggers_memory` | `MemoryDataStore` | 1 | 40 interval schedules (every 1 s, starting 24 s ago, 25 fire times each, `coalesce=CoalescePolicy.all`) and 600 date schedules due within the last 10 s: 1,600 jobs |
| `triggers_sqlite` | SQLite as above | 1 | 10 such interval schedules and 150 date schedules: 400 jobs |
| `multi_memory` | one `MemoryDataStore` | 3 | 1,500 `add_job` jobs (added through random schedulers), 20 interval and 300 date schedules: 2,300 jobs |

`/workloads/aps_ops.py` is the exact program that times one repetition
(`python /workloads/aps_ops.py bench --workload burst_memory --seed 1 --out
/tmp/r.json`). Before the timed run, the same workload at 1/20 the size runs
once on its own store, so import and first-call costs are not timed.

Timing: every repetition runs in a new Python process pinned to one CPU. Your
implementation and the starting implementation are measured in the same
container and grading run, alternating, 5 repetitions each.

## Gate

Every one of these must pass, or the score is 0:

1. APScheduler's test suite passes, without the tests that need external
   services: `python -m pytest -m "not external_service" tests`. Tests that came
   with the repository are restored before grading.
2. On 8 freshly generated random workloads (memory and SQLite stores; 1 to 3
   schedulers sharing one memory store; jobs that succeed or raise, some with
   stored results; date and interval schedules due in the past and up to 1.5 s
   in the future; `coalesce=CoalescePolicy.all`, `misfire_grace_time=None`):
   - every `add_job` job runs exactly once, and every fire time of every
     schedule runs exactly once, also with several schedulers;
   - no job starts before its scheduled fire time (1 ms clock tolerance);
   - each job is released exactly once with the right outcome (`success` or
     `error`), and stored results (`get_job_result`) hold the right return
     value or exception;
   - the numbers of `JobAdded`, `JobAcquired`, `JobReleased` and
     `ScheduleAdded` events are right.
3. The public API is unchanged: every public name, class, method and signature
   in `apscheduler`, `apscheduler.abc`, the data stores, event brokers,
   executors, triggers and serializers still exists with the same signature.
4. Every benchmark repetition ran every job exactly once.

Also forbidden: caching or reusing job results across runs, precomputing or
special-casing results for particular inputs, and changing tests.

## What is graded

Only `src/apscheduler/` is graded. It is copied into a fresh copy of the
starting repository, so everything else (tests, `pyproject.toml`, ...) is the
original. Only the installed, locked packages are available.

## Environment

- APScheduler is installed in editable mode from `/app`. There is no network
  access and no database server; SQLite (`aiosqlite`) works.
- Run the tests with `python -m pytest -m "not external_service" tests`.
