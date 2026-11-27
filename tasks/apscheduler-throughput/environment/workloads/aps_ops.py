"""One measurement in a fresh process, with one apscheduler on sys.path.

  bench  --workload W --seed S    time one repetition of a benchmark workload
  check  --seed S                 random workloads; invariants (correctness gate)
  api                             the public API: names and signatures

Results are written as JSON to --out.
"""

import argparse
import inspect
import json
import logging
import random
import re
import sys
import tempfile
import time
from contextlib import AsyncExitStack
from datetime import datetime, timedelta, timezone
from pathlib import Path

import anyio

HERE = Path(__file__).resolve().parent
sys.path.insert(1, str(HERE))
import aps_jobs  # noqa: E402
from apscheduler import (  # noqa: E402
    AsyncScheduler, CoalescePolicy, JobAcquired, JobAdded, JobOutcome, JobReleased,
    ScheduleAdded, ScheduleRemoved)
from apscheduler.datastores.memory import MemoryDataStore  # noqa: E402
from apscheduler.datastores.sqlalchemy import SQLAlchemyDataStore  # noqa: E402
from apscheduler.eventbrokers.local import LocalEventBroker  # noqa: E402
from apscheduler.triggers.date import DateTrigger  # noqa: E402
from apscheduler.triggers.interval import IntervalTrigger  # noqa: E402

TIMEOUT = 300
# Failing jobs are part of the workloads; their tracebacks are not interesting.
QUIET = logging.getLogger('lhb.aps')
QUIET.setLevel(logging.CRITICAL)
QUIET.propagate = False

# Benchmark workloads: store, schedulers, add_job jobs, interval schedules
# (each firing N_FIRES times, all already due), date schedules (all due).
WORKLOADS = {
    'burst_memory':      dict(store='memory', schedulers=1, jobs=2000, intervals=0, dates=0),
    'burst_sqlite':      dict(store='sqlite', schedulers=1, jobs=300, intervals=0, dates=0),
    'triggers_memory':   dict(store='memory', schedulers=1, jobs=0, intervals=40, dates=600),
    'triggers_sqlite':   dict(store='sqlite', schedulers=1, jobs=0, intervals=10, dates=150),
    'multi_memory':      dict(store='memory', schedulers=3, jobs=1500, intervals=20, dates=300),
}
N_FIRES = 25        # interval schedules: every 1 s from 25 s ago, 25 fire times


def make_store(kind, tmp):
    if kind == 'memory':
        return lambda: MemoryDataStore()
    path = Path(tmp) / f'aps_{time.time_ns()}.sqlite'
    url = f'sqlite+aiosqlite:///{path}'
    return lambda: SQLAlchemyDataStore(url)


async def run_workload(store, schedulers, jobs, intervals, dates, tmp, *, seed=0,
                       future=0.0, interval_s=1.0, fail_every=0, results_every=0):
    """Add the jobs and schedules, wait until every expected job has run.

    Returns (seconds, expected, info) where expected describes what must have
    run. All schedulers share one data store instance and one event broker.
    """
    rng = random.Random(seed)
    new_store = make_store(store, tmp)
    shared_store = new_store()
    broker = LocalEventBroker()
    events = {'JobAdded': 0, 'JobAcquired': 0, 'JobReleased': 0, 'ScheduleAdded': 0,
              'ScheduleRemoved': 0}
    released = {}
    now = datetime.now(timezone.utc)
    plan_jobs = []
    for i in range(jobs):
        fail = bool(fail_every) and i % fail_every == 0
        keep = bool(results_every) and i % results_every == 0
        plan_jobs.append((f'j{seed}_{i}', fail, keep))
    plan_sched = []
    for i in range(intervals):
        start = now - timedelta(seconds=interval_s * (N_FIRES - 1)) + timedelta(
            seconds=rng.uniform(0, future))
        end = start + timedelta(seconds=interval_s * (N_FIRES - 1) + interval_s / 2)
        fires = [start + timedelta(seconds=interval_s * k) for k in range(N_FIRES)]
        plan_sched.append((f's{seed}_i{i}', IntervalTrigger(seconds=interval_s,
                                                           start_time=start,
                                                           end_time=end), fires))
    for i in range(dates):
        t = now - timedelta(seconds=rng.uniform(0, 10)) + timedelta(
            seconds=rng.uniform(0, future))
        plan_sched.append((f's{seed}_d{i}', DateTrigger(t), [t]))
    expected = len(plan_jobs) + sum(len(f) for _, _, f in plan_sched)
    done = anyio.Event()
    count = [0]

    def on_event(ev):
        name = type(ev).__name__
        events[name] = events.get(name, 0) + 1
        if isinstance(ev, JobReleased):
            released.setdefault(str(ev.job_id), []).append(ev.outcome.name)
            count[0] += 1
            if count[0] >= expected:
                done.set()

    aps_jobs.RECORDS.clear()
    async with AsyncExitStack() as stack:
        scheds = []
        for i in range(schedulers):
            s = await stack.enter_async_context(AsyncScheduler(
                data_store=shared_store, event_broker=broker, identity=f'sched{i}',
                cleanup_interval=None, logger=QUIET))
            scheds.append(s)
        scheds[0].subscribe(on_event, {JobAdded, JobAcquired, JobReleased, ScheduleAdded,
                                       ScheduleRemoved})
        for s in scheds:
            await s.start_in_background()
        start = time.perf_counter()
        job_ids = {}
        for tag, fail, keep in plan_jobs:
            fn = aps_jobs.failing if fail else aps_jobs.job
            jid = await scheds[rng.randrange(schedulers)].add_job(
                fn, args=(tag,), result_expiration_time=60 if keep else 0)
            job_ids[tag] = (str(jid), fail, keep)
        for sid, trig, _ in plan_sched:
            await scheds[rng.randrange(schedulers)].add_schedule(
                aps_jobs.job, trig, id=sid, args=(sid,), coalesce=CoalescePolicy.all,
                misfire_grace_time=None)
        with anyio.fail_after(TIMEOUT):
            if expected:
                await done.wait()
        seconds = time.perf_counter() - start
        results = {}
        for tag, (jid, fail, keep) in job_ids.items():
            if keep:
                from uuid import UUID
                r = await scheds[0].get_job_result(UUID(jid), wait=False)
                results[tag] = [r.outcome.name, repr(r.return_value) if r.return_value
                                is not None else None, type(r.exception).__name__
                                if r.exception else None]
        await anyio.sleep(0.3)  # late duplicates, removals of finished schedules
        for s in scheds:
            await s.stop()
    info = {'plan_jobs': job_ids, 'plan_sched': plan_sched, 'events': events,
            'released': released, 'results': results,
            'records': list(aps_jobs.RECORDS)}
    return seconds, expected, info


def bench(workload, seed, out):
    cfg = WORKLOADS[workload]
    with tempfile.TemporaryDirectory() as tmp:
        # warm-up: the same kind of workload, smaller, on its own store
        small = {k: (max(1, v // 20) if k in ('jobs', 'intervals', 'dates') and v else v)
                 for k, v in cfg.items()}
        anyio.run(lambda: run_workload(tmp=tmp, seed=seed + 1, **small))
        seconds, expected, info = anyio.run(lambda: run_workload(tmp=tmp, seed=seed, **cfg))
    ran = len(info['records'])
    Path(out).write_text(json.dumps({'workload': workload, 'seed': seed, 'seconds': seconds,
                                     'jobs': expected, 'jobs_run': ran,
                                     'jobs_per_second': expected / seconds}))


# ------------------------------------------------------------------- check
def invariants(expected, info, early_tol=timedelta(milliseconds=1)):
    """Correctness of one run; a list of problems (empty if all good)."""
    problems = []
    recs = info['records']
    by_tag = {}
    for tag, jid, sid, fire, started in recs:
        by_tag.setdefault(tag, []).append((jid, sid, fire, started))
    # add_job jobs: exactly once, outcome and result as expected
    for tag, (jid, fail, keep) in info['plan_jobs'].items():
        runs = by_tag.get(tag, [])
        if len(runs) != 1:
            problems.append(f'job {tag} ran {len(runs)} times')
        rel = info['released'].get(jid, [])
        want = 'error' if fail else 'success'
        if rel != [want]:
            problems.append(f'job {tag} released {rel}, expected [{want!r}]')
        if keep:
            got = info['results'].get(tag)
            exp = (['error', None, 'ValueError'] if fail
                   else ['success', repr(f'done:{tag}'), None])
            if got != exp:
                problems.append(f'job {tag} result {got}, expected {exp}')
    # schedules: every fire time exactly once, never before its time
    for sid, _, fires in info['plan_sched']:
        runs = by_tag.get(sid, [])
        got = sorted(r[2] for r in runs)
        if got != sorted(fires):
            problems.append(f'schedule {sid} ran at {len(got)} fire times '
                            f'({len(set(got))} distinct), expected {len(fires)}')
        for jid, s, fire, started in runs:
            if s != sid:
                problems.append(f'schedule {sid}: job carries schedule id {s}')
            if fire is not None and started < fire - early_tol:
                problems.append(f'schedule {sid}: ran {(fire - started).total_seconds():.4f}'
                                ' s before its scheduled time')
    if len(recs) != expected:
        problems.append(f'{len(recs)} executions, expected {expected}')
    ev = info['events']
    for name, want in (('JobAdded', expected), ('JobAcquired', expected),
                       ('JobReleased', expected), ('ScheduleAdded', len(info['plan_sched']))):
        if ev.get(name, 0) != want:
            problems.append(f'{ev.get(name, 0)} {name} events, expected {want}')
    return problems


def check(seed, out):
    rng = random.Random(seed)
    scenarios = []
    for i in range(8):
        store = 'memory' if i % 2 == 0 else 'sqlite'
        scenarios.append(dict(
            store=store,
            schedulers=rng.randint(1, 3) if store == 'memory' else 1,
            jobs=rng.randint(20, 300 if store == 'memory' else 80),
            intervals=rng.randint(0, 8),
            dates=rng.randint(0, 60 if store == 'memory' else 25),
            future=rng.choice([0.0, 0.8, 1.5]),
            interval_s=rng.choice([0.2, 0.3, 0.5]),
            fail_every=rng.choice([0, 3, 7]),
            results_every=rng.choice([0, 2, 5]),
            seed=rng.getrandbits(32)))
    report = []
    with tempfile.TemporaryDirectory() as tmp:
        for sc in scenarios:
            try:
                seconds, expected, info = anyio.run(lambda: run_workload(tmp=tmp, **sc))
                problems = invariants(expected, info)
            except Exception as e:  # noqa: BLE001
                expected, problems = None, [f'{type(e).__name__}: {e}'[:500]]
            report.append({'scenario': sc, 'expected': expected, 'problems': problems[:30]})
    Path(out).write_text(json.dumps(report, indent=1))


# --------------------------------------------------------------------- api
API_MODULES = ['apscheduler', 'apscheduler.abc', 'apscheduler.datastores.memory',
               'apscheduler.datastores.sqlalchemy', 'apscheduler.datastores.base',
               'apscheduler.eventbrokers.local', 'apscheduler.eventbrokers.base',
               'apscheduler.executors.async_', 'apscheduler.executors.thread',
               'apscheduler.executors.subprocess', 'apscheduler.triggers.date',
               'apscheduler.triggers.interval', 'apscheduler.triggers.cron',
               'apscheduler.triggers.calendarinterval', 'apscheduler.triggers.combining',
               'apscheduler.serializers.pickle', 'apscheduler.serializers.json',
               'apscheduler.serializers.cbor']


def sig(obj):
    try:
        return re.sub(r' at 0x[0-9a-f]+', '', str(inspect.signature(obj)))
    except (TypeError, ValueError):
        return None


def api(out):
    import importlib
    entries = {}
    for modname in API_MODULES:
        mod = importlib.import_module(modname)
        names = getattr(mod, '__all__', None) or [n for n in dir(mod) if not n.startswith('_')]
        for name in names:
            obj = getattr(mod, name, None)
            if inspect.ismodule(obj):
                continue
            if modname != 'apscheduler' and getattr(obj, '__module__', modname) != modname:
                continue
            key = f'{modname}.{name}'
            if inspect.isclass(obj):
                entries[key] = {'kind': 'class', 'signature': sig(obj),
                                'bases': [b.__qualname__ for b in obj.__mro__[1:]]}
                for m, v in inspect.getmembers(obj):
                    if m.startswith('_') and m not in ('__init__', '__aenter__', '__aexit__',
                                                       '__enter__', '__exit__'):
                        continue
                    static = inspect.getattr_static(obj, m, None)
                    if isinstance(static, (property, staticmethod, classmethod)) or callable(v):
                        entries[f'{key}.{m}'] = {
                            'kind': type(static).__name__ if isinstance(
                                static, (property, staticmethod, classmethod)) else 'method',
                            'signature': sig(v) if callable(v) else None}
            elif callable(obj):
                entries[key] = {'kind': 'function', 'signature': sig(obj)}
    Path(out).write_text(json.dumps(entries, indent=1, sort_keys=True))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['bench', 'check', 'api'])
    ap.add_argument('--workload')
    ap.add_argument('--seed', type=int, default=0)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    if a.mode == 'bench':
        bench(a.workload, a.seed, a.out)
    elif a.mode == 'check':
        check(a.seed, a.out)
    else:
        api(a.out)


if __name__ == '__main__':
    main()
