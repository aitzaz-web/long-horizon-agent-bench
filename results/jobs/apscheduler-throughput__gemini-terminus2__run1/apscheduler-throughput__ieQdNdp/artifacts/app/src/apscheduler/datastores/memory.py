from __future__ import annotations

from bisect import bisect_left, bisect_right, insort_right
from collections import defaultdict, deque
from collections.abc import Iterable, Sequence
from datetime import MAXYEAR, UTC, datetime, timedelta
from functools import partial
from heapq import heapify, heappop, heappush
from uuid import UUID

import attrs

from .. import JobOutcome
from .._enums import ConflictPolicy
from .._events import (
    JobAcquired,
    JobAdded,
    JobReleased,
    ScheduleAdded,
    ScheduleRemoved,
    ScheduleUpdated,
    TaskAdded,
    TaskRemoved,
    TaskUpdated,
    _make_job_acquired,
    _make_job_added,
    _make_schedule_added,
    _make_schedule_updated,
)
from .._exceptions import ConflictingIdError, TaskLookupError
from .._structures import Job, JobResult, Schedule, ScheduleResult, Task
from .._utils import create_repr
from ..eventbrokers.local import LocalEventBroker
from .base import BaseDataStore

max_datetime = datetime(MAXYEAR, 12, 31, 23, 59, 59, 999999, tzinfo=UTC)
_obj_setattr = object.__setattr__


def _sched_key(schedule: Schedule) -> datetime:
    nft = schedule.next_fire_time
    return max_datetime if nft is None else nft


@attrs.define(eq=False, repr=False)
class MemoryDataStore(BaseDataStore):
    """
    Stores scheduler data in memory, without serializing it.

    Can be shared between multiple schedulers within the same event loop.
    """

    _tasks: dict[str, Task] = attrs.Factory(dict)
    _schedules: list[Schedule] = attrs.Factory(list)
    _schedules_by_id: dict[str, Schedule] = attrs.Factory(dict)
    _schedules_by_task_id: dict[str, set[Schedule]] = attrs.Factory(
        partial(defaultdict, set)
    )
    _jobs_by_id: dict[UUID, Job] = attrs.Factory(dict)
    _jobs_by_task_id: dict[str, set[Job]] = attrs.Factory(partial(defaultdict, set))
    _jobs_by_schedule_id: dict[str, set[Job]] = attrs.Factory(partial(defaultdict, set))
    _job_results: dict[UUID, JobResult] = attrs.Factory(dict)

    _next_seq: int = attrs.field(init=False, default=0)
    _pending_by_task: dict[str, deque[tuple[int, Job]]] = attrs.field(
        init=False, factory=dict
    )
    _acquired_jobs: dict[UUID, tuple[int, Job]] = attrs.field(init=False, factory=dict)
    _min_acquired_until: datetime | None = attrs.field(init=False, default=None)
    _deadline_counts: dict[str, int] = attrs.field(init=False, factory=dict)
    _schedule_job_counts: dict[str, int] = attrs.field(init=False, factory=dict)

    def __attrs_post_init__(self) -> None:
        if self._jobs_by_id:
            for job in self._jobs_by_id.values():
                self._index_job(job)

    def _index_job(self, job: Job) -> None:
        seq = self._next_seq
        self._next_seq = seq + 1
        if job.acquired_until is not None:
            self._acquired_jobs[job.id] = (seq, job)
            if (
                self._min_acquired_until is None
                or job.acquired_until < self._min_acquired_until
            ):
                self._min_acquired_until = job.acquired_until
        else:
            q = self._pending_by_task.get(job.task_id)
            if q is None:
                q = deque()
                self._pending_by_task[job.task_id] = q
            q.append((seq, job))
            if job.start_deadline is not None:
                self._deadline_counts[job.task_id] = (
                    self._deadline_counts.get(job.task_id, 0) + 1
                )

        if job.schedule_id is not None:
            self._schedule_job_counts[job.schedule_id] = (
                self._schedule_job_counts.get(job.schedule_id, 0) + 1
            )

    def __repr__(self) -> str:
        return create_repr(self)

    def _find_schedule_index(self, schedule: Schedule) -> int:
        k = _sched_key(schedule)
        left_index = bisect_left(self._schedules, k, key=_sched_key)
        right_index = bisect_right(self._schedules, k, key=_sched_key)
        return self._schedules.index(schedule, left_index, right_index + 1)

    async def get_schedules(self, ids: set[str] | None = None) -> list[Schedule]:
        if ids is None:
            return self._schedules.copy()

        return [schedule for schedule in self._schedules if schedule.id in ids]

    async def add_task(self, task: Task) -> None:
        old_task = self._tasks.get(task.id)
        if old_task is not None:
            _obj_setattr(task, "running_jobs", old_task.running_jobs)
            self._tasks[task.id] = task
            await self._event_broker.publish(TaskUpdated(task_id=task.id))
        else:
            self._tasks[task.id] = task
            await self._event_broker.publish(TaskAdded(task_id=task.id))

    async def remove_task(self, task_id: str) -> None:
        try:
            del self._tasks[task_id]
        except KeyError:
            raise TaskLookupError(task_id) from None

        await self._event_broker.publish(TaskRemoved(task_id=task_id))

    async def get_task(self, task_id: str) -> Task:
        try:
            return self._tasks[task_id]
        except KeyError:
            raise TaskLookupError(task_id) from None

    async def get_tasks(self) -> list[Task]:
        return sorted(self._tasks.values())

    def _add_schedule_sync(
        self, schedule: Schedule, conflict_policy: ConflictPolicy
    ) -> None:
        old_schedule = self._schedules_by_id.get(schedule.id)
        if old_schedule is not None:
            if conflict_policy is ConflictPolicy.do_nothing:
                return
            elif conflict_policy is ConflictPolicy.exception:
                raise ConflictingIdError(schedule.id)
            index = self._find_schedule_index(old_schedule)
            del self._schedules[index]
        self._schedules_by_id[schedule.id] = schedule
        insort_right(self._schedules, schedule, key=_sched_key)
        event = (
            _make_schedule_updated(
                schedule.id, schedule.task_id, schedule.next_fire_time
            )
            if old_schedule is not None
            else _make_schedule_added(
                schedule.id, schedule.task_id, schedule.next_fire_time
            )
        )
        self._event_broker._publish_local_sync(event)  # type: ignore[attr-defined]

    async def add_schedule(
        self, schedule: Schedule, conflict_policy: ConflictPolicy
    ) -> None:
        old_schedule = self._schedules_by_id.get(schedule.id)
        if old_schedule is not None:
            if conflict_policy is ConflictPolicy.do_nothing:
                return
            elif conflict_policy is ConflictPolicy.exception:
                raise ConflictingIdError(schedule.id)

            index = self._find_schedule_index(old_schedule)
            del self._schedules[index]

        self._schedules_by_id[schedule.id] = schedule
        insort_right(self._schedules, schedule, key=_sched_key)

        event: ScheduleUpdated | ScheduleAdded
        if old_schedule is not None:
            event = _make_schedule_updated(
                schedule.id, schedule.task_id, schedule.next_fire_time
            )
        else:
            event = _make_schedule_added(
                schedule.id, schedule.task_id, schedule.next_fire_time
            )

        eb = self._event_broker
        if type(eb) is LocalEventBroker:
            eb._publish_local_sync(event)
        else:
            await eb.publish(event)

    async def remove_schedules(
        self, ids: Iterable[str], *, finished: bool = False
    ) -> None:
        for schedule_id in ids:
            schedule = self._schedules_by_id.pop(schedule_id, None)
            if schedule:
                index = self._find_schedule_index(schedule)
                del self._schedules[index]
                event = ScheduleRemoved(
                    schedule_id=schedule.id,
                    task_id=schedule.task_id,
                    finished=finished,
                )
                await self._event_broker.publish(event)

    async def acquire_schedules(
        self, scheduler_id: str, lease_duration: timedelta, limit: int
    ) -> list[Schedule]:
        now = datetime.now(UTC)
        acquired_until = now + lease_duration
        schedules: list[Schedule] = []
        for schedule in self._schedules:
            nft = schedule.next_fire_time
            if nft is None or nft > now:
                break
            elif schedule.paused:
                continue
            elif schedule.acquired_until is not None:
                if (
                    schedule.acquired_by != scheduler_id
                    and now <= schedule.acquired_until
                ):
                    continue

            schedules.append(schedule)
            _obj_setattr(schedule, "acquired_by", scheduler_id)
            _obj_setattr(schedule, "acquired_until", acquired_until)
            if len(schedules) == limit:
                break

        return schedules

    async def release_schedules(
        self, scheduler_id: str, results: Sequence[ScheduleResult]
    ) -> None:
        if not results:
            return
        schedules = self._schedules
        schedules_by_id = self._schedules_by_id
        eb = self._event_broker
        is_local = type(eb) is LocalEventBroker

        if len(results) == 1:
            result = results[0]
            schedule = schedules_by_id[result.schedule_id]
            index = self._find_schedule_index(schedule)
            del schedules[index]
            _obj_setattr(schedule, "last_fire_time", result.last_fire_time)
            _obj_setattr(schedule, "next_fire_time", result.next_fire_time)
            _obj_setattr(schedule, "acquired_by", None)
            _obj_setattr(schedule, "acquired_until", None)
            insort_right(schedules, schedule, key=_sched_key)
            ev = _make_schedule_updated(
                result.schedule_id, schedule.task_id, result.next_fire_time
            )
            if is_local:
                eb._publish_local_sync(ev)
            else:
                await eb.publish(ev)
            return

        events: list[ScheduleUpdated] = []
        for result in results:
            schedule = schedules_by_id[result.schedule_id]
            _obj_setattr(schedule, "last_fire_time", result.last_fire_time)
            _obj_setattr(schedule, "next_fire_time", result.next_fire_time)
            _obj_setattr(schedule, "acquired_by", None)
            _obj_setattr(schedule, "acquired_until", None)
            events.append(
                _make_schedule_updated(
                    result.schedule_id, schedule.task_id, result.next_fire_time
                )
            )
        schedules.sort(key=_sched_key)
        if is_local:
            pub_sync = eb._publish_local_sync
            for ev in events:
                pub_sync(ev)
        else:
            publish = eb.publish
            for ev in events:
                await publish(ev)

    async def get_next_schedule_run_time(self) -> datetime | None:
        for schedule in self._schedules:
            if schedule.next_fire_time is None:
                break
            elif schedule.paused or schedule.acquired_by is not None:
                continue

            return schedule.next_fire_time

        return None

    def _add_job_sync(self, job: Job) -> None:
        self._jobs_by_id[job.id] = job
        self._index_job(job)
        self._event_broker._publish_local_sync(  # type: ignore[attr-defined]
            _make_job_added(job.id, job.task_id, job.schedule_id, job.created_at)
        )

    async def add_job(self, job: Job) -> None:
        self._jobs_by_id[job.id] = job
        self._index_job(job)
        event = _make_job_added(job.id, job.task_id, job.schedule_id, job.created_at)
        eb = self._event_broker
        if type(eb) is LocalEventBroker:
            eb._publish_local_sync(event)
        else:
            await eb.publish(event)

    async def _add_jobs(self, jobs: Sequence[Job]) -> None:
        eb = self._event_broker
        jobs_by_id = self._jobs_by_id
        index_job = self._index_job
        if type(eb) is LocalEventBroker:
            pub_sync = eb._publish_local_sync
            for job in jobs:
                jobs_by_id[job.id] = job
                index_job(job)
                pub_sync(
                    _make_job_added(
                        job.id, job.task_id, job.schedule_id, job.created_at
                    )
                )
        else:
            publish = eb.publish
            for job in jobs:
                jobs_by_id[job.id] = job
                index_job(job)
                await publish(
                    _make_job_added(
                        job.id, job.task_id, job.schedule_id, job.created_at
                    )
                )

    async def get_jobs(self, ids: Iterable[UUID] | None = None) -> list[Job]:
        if ids is None:
            return list(self._jobs_by_id.values())

        ids_set = frozenset(ids)
        return [job for job in self._jobs_by_id.values() if job.id in ids_set]

    def _requeue_expired_leases(self, now: datetime) -> None:
        new_min: datetime | None = None
        expired: list[tuple[int, Job]] = []
        for jid, (seq, job) in list(self._acquired_jobs.items()):
            au = job.acquired_until
            if au is not None and au >= now:
                if new_min is None or au < new_min:
                    new_min = au
            else:
                del self._acquired_jobs[jid]
                task = self._tasks[job.task_id]
                _obj_setattr(task, "running_jobs", task.running_jobs - 1)
                _obj_setattr(job, "acquired_by", None)
                _obj_setattr(job, "acquired_until", None)
                expired.append((seq, job))

        self._min_acquired_until = new_min
        for seq, job in expired:
            q = self._pending_by_task.get(job.task_id)
            if q is None:
                q = deque([(seq, job)])
                self._pending_by_task[job.task_id] = q
            elif not q or seq < q[0][0]:
                q.appendleft((seq, job))
            else:
                items = list(q)
                insort_right(items, (seq, job), key=lambda x: x[0])
                self._pending_by_task[job.task_id] = deque(items)
            if job.start_deadline is not None:
                self._deadline_counts[job.task_id] = (
                    self._deadline_counts.get(job.task_id, 0) + 1
                )

    def _decrement_deadline(self, task_id: str) -> None:
        cnt = self._deadline_counts.get(task_id, 0) - 1
        if cnt <= 0:
            self._deadline_counts.pop(task_id, None)
        else:
            self._deadline_counts[task_id] = cnt

    def _acquire_jobs_sync(
        self, scheduler_id: str, lease_duration: timedelta, limit: int
    ) -> list[Job] | None:
        if limit <= 0:
            return []
        now = datetime.now(UTC)
        if (
            self._acquired_jobs
            and self._min_acquired_until is not None
            and self._min_acquired_until < now
        ):
            self._requeue_expired_leases(now)

        pending_by_task = self._pending_by_task
        if not pending_by_task:
            return []

        if len(pending_by_task) == 1 and not self._deadline_counts:
            task_id, q = next(iter(pending_by_task.items()))
            task = self._tasks[task_id]
            rj = task.running_jobs
            max_rj = task.max_running_jobs
            if max_rj is not None:
                avail = max_rj - rj
                if avail <= 0:
                    return []
                if avail > limit:
                    avail = limit
            else:
                avail = len(q) if len(q) < limit else limit

            acquired_until = now + lease_duration
            n = avail if avail < len(q) else len(q)
            pub_sync = self._event_broker._publish_local_sync  # type: ignore[attr-defined]
            if n == 1:
                seq, job = q.popleft()
                if not q:
                    del pending_by_task[task_id]
                _obj_setattr(job, "acquired_by", scheduler_id)
                _obj_setattr(job, "acquired_until", acquired_until)
                self._acquired_jobs[job.id] = (seq, job)
                _obj_setattr(task, "running_jobs", rj + 1)
                if (
                    self._min_acquired_until is None
                    or acquired_until < self._min_acquired_until
                ):
                    self._min_acquired_until = acquired_until
                pub_sync(_make_job_acquired(now, job, scheduler_id))
                return [job]

            jobs: list[Job] = []
            acquired_jobs = self._acquired_jobs
            for _ in range(n):
                seq, job = q.popleft()
                _obj_setattr(job, "acquired_by", scheduler_id)
                _obj_setattr(job, "acquired_until", acquired_until)
                acquired_jobs[job.id] = (seq, job)
                jobs.append(job)
            if not q:
                del pending_by_task[task_id]
            _obj_setattr(task, "running_jobs", rj + n)
            if (
                self._min_acquired_until is None
                or acquired_until < self._min_acquired_until
            ):
                self._min_acquired_until = acquired_until
            for job in jobs:
                pub_sync(_make_job_acquired(now, job, scheduler_id))
            return jobs

        return None

    def _release_job_sync(self, scheduler_id: str, job: Job, result: JobResult) -> None:
        if result.expires_at > result.finished_at:
            self._job_results[result.job_id] = result
        if job.acquired_by:
            task = self._tasks[job.task_id]
            _obj_setattr(task, "running_jobs", task.running_jobs - 1)
        was_acquired = self._acquired_jobs.pop(result.job_id, None)
        if was_acquired is not None and not self._acquired_jobs:
            self._min_acquired_until = None
        job = self._jobs_by_id.pop(result.job_id)
        if was_acquired is None:
            q = self._pending_by_task.get(job.task_id)
            if q is not None:
                for idx, (_, j_item) in enumerate(q):
                    if j_item.id == job.id:
                        del q[idx]
                        if job.start_deadline is not None:
                            self._decrement_deadline(job.task_id)
                        if not q:
                            del self._pending_by_task[job.task_id]
                        break
        if job.schedule_id is not None:
            cnt = self._schedule_job_counts.get(job.schedule_id, 0) - 1
            if cnt <= 0:
                self._schedule_job_counts.pop(job.schedule_id, None)
            else:
                self._schedule_job_counts[job.schedule_id] = cnt
        self._event_broker._publish_local_sync(  # type: ignore[attr-defined]
            JobReleased.from_result(
                result,
                scheduler_id,
                job.task_id,
                job.schedule_id,
                job.scheduled_fire_time,
            )
        )

    async def acquire_jobs(
        self, scheduler_id: str, lease_duration: timedelta, limit: int | None = None
    ) -> list[Job]:
        if limit == 0:
            return []

        now = datetime.now(UTC)
        if (
            self._acquired_jobs
            and self._min_acquired_until is not None
            and self._min_acquired_until < now
        ):
            self._requeue_expired_leases(now)

        pending_by_task = self._pending_by_task
        if not pending_by_task:
            return []

        # Ultra-fast path: single task with pending jobs and no start_deadlines
        if len(pending_by_task) == 1 and not self._deadline_counts:
            task_id, q = next(iter(pending_by_task.items()))
            task = self._tasks[task_id]
            rj = task.running_jobs
            max_rj = task.max_running_jobs
            if max_rj is not None:
                avail = max_rj - rj
                if avail <= 0:
                    return []
                if limit is not None and avail > limit:
                    avail = limit
            else:
                avail = len(q) if limit is None else min(len(q), limit)

            acquired_until = now + lease_duration
            n = avail if avail < len(q) else len(q)
            if n == 1:
                seq, job = q.popleft()
                if not q:
                    del pending_by_task[task_id]
                _obj_setattr(job, "acquired_by", scheduler_id)
                _obj_setattr(job, "acquired_until", acquired_until)
                self._acquired_jobs[job.id] = (seq, job)
                _obj_setattr(task, "running_jobs", rj + 1)
                if (
                    self._min_acquired_until is None
                    or acquired_until < self._min_acquired_until
                ):
                    self._min_acquired_until = acquired_until
                ev = _make_job_acquired(now, job, scheduler_id)
                eb = self._event_broker
                if type(eb) is LocalEventBroker:
                    eb._publish_local_sync(ev)
                else:
                    await eb.publish(ev)
                return [job]

            jobs: list[Job] = []
            acquired_jobs = self._acquired_jobs
            for _ in range(n):
                seq, job = q.popleft()
                _obj_setattr(job, "acquired_by", scheduler_id)
                _obj_setattr(job, "acquired_until", acquired_until)
                acquired_jobs[job.id] = (seq, job)
                jobs.append(job)

            if not q:
                del pending_by_task[task_id]

            _obj_setattr(task, "running_jobs", rj + n)
            if (
                self._min_acquired_until is None
                or acquired_until < self._min_acquired_until
            ):
                self._min_acquired_until = acquired_until

            eb = self._event_broker
            if type(eb) is LocalEventBroker:
                pub_sync = eb._publish_local_sync
                for job in jobs:
                    pub_sync(_make_job_acquired(now, job, scheduler_id))
            else:
                publish = eb.publish
                for job in jobs:
                    await publish(_make_job_acquired(now, job, scheduler_id))

            return jobs

        # General path: multiple tasks and/or jobs with start_deadline
        acquired_until = now + lease_duration
        jobs = []
        job_results: dict[Job, JobResult] = {}
        heap: list[tuple[int, str]] = []
        tasks = self._tasks
        deadline_counts = self._deadline_counts

        for task_id, q in list(pending_by_task.items()):
            if not q:
                del pending_by_task[task_id]
                continue
            task = tasks[task_id]
            has_slot = (
                task.max_running_jobs is None
                or task.running_jobs < task.max_running_jobs
            )
            if has_slot or task_id in deadline_counts:
                heap.append((q[0][0], task_id))

        if not heap:
            return []

        heapify(heap)
        acquired_jobs = self._acquired_jobs

        while heap:
            _, task_id = heappop(heap)
            q = pending_by_task.get(task_id)
            if not q:
                continue
            task = tasks[task_id]
            _, job = q[0]

            if job.start_deadline is not None and job.start_deadline < now:
                q.popleft()
                self._decrement_deadline(task_id)
                job_results[job] = JobResult(
                    job_id=job.id,
                    outcome=JobOutcome.missed_start_deadline,
                    finished_at=now,
                    expires_at=now + job.result_expiration_time,
                )
                if not q:
                    del pending_by_task[task_id]
                else:
                    has_slot = (
                        task.max_running_jobs is None
                        or task.running_jobs < task.max_running_jobs
                    )
                    if has_slot or task_id in deadline_counts:
                        heappush(heap, (q[0][0], task_id))
                continue

            if (
                task.max_running_jobs is not None
                and task.running_jobs >= task.max_running_jobs
            ):
                if task_id in deadline_counts:
                    kept: deque[tuple[int, Job]] = deque()
                    for seq_item, j_item in q:
                        if (
                            j_item.start_deadline is not None
                            and j_item.start_deadline < now
                        ):
                            self._decrement_deadline(task_id)
                            job_results[j_item] = JobResult(
                                job_id=j_item.id,
                                outcome=JobOutcome.missed_start_deadline,
                                finished_at=now,
                                expires_at=now + j_item.result_expiration_time,
                            )
                        else:
                            kept.append((seq_item, j_item))
                    if kept:
                        pending_by_task[task_id] = kept
                    else:
                        del pending_by_task[task_id]
                continue

            seq, job = q.popleft()
            if job.start_deadline is not None:
                self._decrement_deadline(task_id)

            jobs.append(job)
            _obj_setattr(job, "acquired_by", scheduler_id)
            _obj_setattr(job, "acquired_until", acquired_until)
            acquired_jobs[job.id] = (seq, job)
            _obj_setattr(task, "running_jobs", task.running_jobs + 1)
            if (
                self._min_acquired_until is None
                or acquired_until < self._min_acquired_until
            ):
                self._min_acquired_until = acquired_until

            if not q:
                del pending_by_task[task_id]
            else:
                has_slot = (
                    task.max_running_jobs is None
                    or task.running_jobs < task.max_running_jobs
                )
                if has_slot or task_id in deadline_counts:
                    heappush(heap, (q[0][0], task_id))

            if limit is not None and len(jobs) == limit:
                break

        eb = self._event_broker
        if type(eb) is LocalEventBroker:
            pub_sync = eb._publish_local_sync
            for job in jobs:
                pub_sync(_make_job_acquired(now, job, scheduler_id))
        else:
            publish = eb.publish
            for job in jobs:
                await publish(_make_job_acquired(now, job, scheduler_id))

        for job, result in job_results.items():
            await self.release_job(scheduler_id, job, result)

        return jobs

    async def release_job(self, scheduler_id: str, job: Job, result: JobResult) -> None:
        if result.expires_at > result.finished_at:
            self._job_results[result.job_id] = result

        if job.acquired_by:
            task = self._tasks[job.task_id]
            _obj_setattr(task, "running_jobs", task.running_jobs - 1)

        was_acquired = self._acquired_jobs.pop(result.job_id, None)
        if was_acquired is not None and not self._acquired_jobs:
            self._min_acquired_until = None

        job = self._jobs_by_id.pop(result.job_id)

        if was_acquired is None:
            q = self._pending_by_task.get(job.task_id)
            if q is not None:
                for idx, (_, j_item) in enumerate(q):
                    if j_item.id == job.id:
                        del q[idx]
                        if job.start_deadline is not None:
                            self._decrement_deadline(job.task_id)
                        if not q:
                            del self._pending_by_task[job.task_id]
                        break

        if job.schedule_id is not None:
            cnt = self._schedule_job_counts.get(job.schedule_id, 0) - 1
            if cnt <= 0:
                self._schedule_job_counts.pop(job.schedule_id, None)
            else:
                self._schedule_job_counts[job.schedule_id] = cnt

        ev = JobReleased.from_result(
            result,
            scheduler_id,
            job.task_id,
            job.schedule_id,
            job.scheduled_fire_time,
        )
        eb = self._event_broker
        if type(eb) is LocalEventBroker:
            eb._publish_local_sync(ev)
        else:
            await eb.publish(ev)

    async def get_job_result(self, job_id: UUID) -> JobResult | None:
        return self._job_results.pop(job_id, None)

    async def extend_acquired_schedule_leases(
        self, scheduler_id: str, schedule_ids: set[str], duration: timedelta
    ) -> None:
        acquired_until = datetime.now(UTC) + duration
        schedules_by_id = self._schedules_by_id
        for sid in schedule_ids:
            schedule = schedules_by_id.get(sid)
            if schedule is not None and schedule.acquired_by == scheduler_id:
                _obj_setattr(schedule, "acquired_until", acquired_until)

    async def extend_acquired_job_leases(
        self, scheduler_id: str, job_ids: set[UUID], duration: timedelta
    ) -> None:
        acquired_until = datetime.now(UTC) + duration
        acquired_jobs = self._acquired_jobs
        for jid in job_ids:
            entry = acquired_jobs.get(jid)
            if entry is not None and entry[1].acquired_by == scheduler_id:
                _obj_setattr(entry[1], "acquired_until", acquired_until)

        if acquired_jobs:
            self._min_acquired_until = min(
                entry[1].acquired_until
                for entry in acquired_jobs.values()
                if entry[1].acquired_until is not None
            )

    async def reap_abandoned_jobs(self, scheduler_id: str) -> None:
        if not self._acquired_jobs:
            return
        now = datetime.now(UTC)
        for _, job in list(self._acquired_jobs.values()):
            if job.acquired_by == scheduler_id:
                result = JobResult.from_job(
                    job=job, outcome=JobOutcome.abandoned, finished_at=now
                )
                await self.release_job(job.acquired_by, job, result)

    async def cleanup(self) -> None:
        now = datetime.now(UTC)
        expired_job_ids = [
            result.job_id
            for result in self._job_results.values()
            if result.expires_at <= now
        ]
        for job_id in expired_job_ids:
            del self._job_results[job_id]

        expired_jobs = [
            job
            for _, job in self._acquired_jobs.values()
            if job.acquired_until is not None and job.acquired_until < now
        ]
        for job in expired_jobs:
            result = JobResult.from_job(
                job=job, outcome=JobOutcome.abandoned, finished_at=now
            )
            assert job.acquired_by is not None
            await self.release_job(job.acquired_by, job, result)

        for schedule in self._schedules:
            if schedule.acquired_until is not None and schedule.acquired_until < now:
                _obj_setattr(schedule, "acquired_by", None)
                _obj_setattr(schedule, "acquired_until", None)
                event = _make_schedule_updated(
                    schedule.id, schedule.task_id, schedule.next_fire_time
                )
                await self._event_broker.publish(event)

        finished_schedule_ids = [
            schedule_id
            for schedule_id, schedule in self._schedules_by_id.items()
            if schedule.next_fire_time is None
            and schedule_id not in self._schedule_job_counts
        ]
        await self.remove_schedules(finished_schedule_ids, finished=True)
