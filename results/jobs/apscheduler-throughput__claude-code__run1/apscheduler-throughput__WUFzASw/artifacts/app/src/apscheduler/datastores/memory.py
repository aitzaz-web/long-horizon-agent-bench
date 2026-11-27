from __future__ import annotations

from bisect import bisect_left, bisect_right, insort_right
from heapq import heapify, heappop, heappush, heapreplace
from collections import defaultdict, deque
from collections.abc import Iterable, Sequence
from datetime import MAXYEAR, UTC, datetime, timedelta
from functools import partial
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
)
from .._exceptions import ConflictingIdError, TaskLookupError
from .._structures import Job, JobResult, Schedule, ScheduleResult, Task
from .._utils import create_repr
from .base import BaseDataStore

max_datetime = datetime(MAXYEAR, 12, 31, 23, 59, 59, 999999, tzinfo=UTC)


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
    # Not yet acquired jobs, by task ID, as (sequence number, job) in insertion order
    _pending_jobs: dict[str, deque] = attrs.field(init=False, factory=dict)
    _job_seqs: dict[UUID, int] = attrs.field(init=False, factory=dict)
    _next_job_seq: int = attrs.field(init=False, default=0)
    # Acquired jobs, and a lower bound for the earliest lease expiration among them
    _acquired_jobs: dict[UUID, Job] = attrs.field(init=False, factory=dict)
    _earliest_lease_expiry: datetime = attrs.field(init=False, default=max_datetime)
    # Start deadlines of jobs, as (deadline, sequence number, job)
    _deadlines: list = attrs.field(init=False, factory=list)

    def __repr__(self) -> str:
        return create_repr(self)

    def _find_schedule_index(self, schedule: Schedule) -> int:
        left_index = bisect_left(self._schedules, schedule)
        right_index = bisect_right(self._schedules, schedule)
        return self._schedules.index(schedule, left_index, right_index + 1)

    async def get_schedules(self, ids: set[str] | None = None) -> list[Schedule]:
        if ids is None:
            return self._schedules.copy()

        return [
            schedule
            for schedule in self._schedules
            if ids is None or schedule.id in ids
        ]

    async def add_task(self, task: Task) -> None:
        if task.id in self._tasks:
            task.running_jobs = self._tasks[task.id].running_jobs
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
            self._schedules_by_task_id[old_schedule.task_id].remove(old_schedule)

        self._schedules_by_id[schedule.id] = schedule
        self._schedules_by_task_id[schedule.task_id].add(schedule)
        insort_right(self._schedules, schedule)

        event: ScheduleUpdated | ScheduleAdded
        if old_schedule is not None:
            event = ScheduleUpdated(
                schedule_id=schedule.id,
                task_id=schedule.task_id,
                next_fire_time=schedule.next_fire_time,
            )
        else:
            event = ScheduleAdded(
                schedule_id=schedule.id,
                task_id=schedule.task_id,
                next_fire_time=schedule.next_fire_time,
            )

        await self._event_broker.publish(event)

    async def remove_schedules(
        self, ids: Iterable[str], *, finished: bool = False
    ) -> None:
        for schedule_id in ids:
            schedule = self._schedules_by_id.pop(schedule_id, None)
            if schedule:
                self._schedules.remove(schedule)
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
            if schedule.next_fire_time is None or schedule.next_fire_time > now:
                # The schedule is either exhausted or not yet due. There will be no
                # schedules that are due after this one, so we can stop here.
                break
            elif schedule.paused:
                # The schedule is paused
                continue
            elif schedule.acquired_until is not None:
                if (
                    schedule.acquired_by != scheduler_id
                    and now <= schedule.acquired_until
                ):
                    # The schedule has been acquired by another scheduler and the
                    # timeout has not expired yet
                    continue

            schedules.append(schedule)
            schedule.acquired_by = scheduler_id
            schedule.acquired_until = acquired_until
            if len(schedules) == limit:
                break

        return schedules

    async def release_schedules(
        self, scheduler_id: str, results: Sequence[ScheduleResult]
    ) -> None:
        # Send update events for schedules
        for result in results:
            # Remove the schedule
            schedule = self._schedules_by_id[result.schedule_id]
            index = self._find_schedule_index(schedule)
            del self._schedules[index]

            # Re-add the schedule to its new position
            schedule.last_fire_time = result.last_fire_time
            schedule.next_fire_time = result.next_fire_time
            schedule.acquired_by = None
            schedule.acquired_until = None
            insort_right(self._schedules, schedule)
            event = ScheduleUpdated(
                schedule_id=result.schedule_id,
                task_id=schedule.task_id,
                next_fire_time=result.next_fire_time,
            )
            await self._event_broker.publish(event)

    async def get_next_schedule_run_time(self) -> datetime | None:
        for schedule in self._schedules:
            if schedule.next_fire_time is None:
                # Exhausted schedules sort last, so no eligible schedule can follow
                break
            elif schedule.paused or schedule.acquired_by is not None:
                # Paused and already acquired schedules are not active; they will be
                # announced via an event when they become relevant again
                continue

            return schedule.next_fire_time

        return None

    async def add_job(self, job: Job) -> None:
        self._jobs_by_id[job.id] = job
        seq = self._job_seqs[job.id] = self._next_job_seq
        self._next_job_seq = seq + 1
        pending = self._pending_jobs.get(job.task_id)
        if pending is None:
            pending = self._pending_jobs[job.task_id] = deque()

        pending.append((seq, job))
        if job.start_deadline is not None:
            heappush(self._deadlines, (job.start_deadline, seq, job))

        if job.schedule_id is not None:
            self._jobs_by_schedule_id[job.schedule_id].add(job)

        event = JobAdded(
            job_id=job.id,
            task_id=job.task_id,
            schedule_id=job.schedule_id,
        )
        await self._event_broker.publish(event)

    async def get_jobs(self, ids: Iterable[UUID] | None = None) -> list[Job]:
        if ids is not None:
            ids = frozenset(ids)

        if ids is None:
            return list(self._jobs_by_id.values())

        return [
            job for job in self._jobs_by_id.values() if ids is None or job.id in ids
        ]

    def _requeue_expired_jobs(self, now: datetime) -> None:
        earliest = max_datetime
        for job in list(self._acquired_jobs.values()):
            acquired_until = job.acquired_until
            if acquired_until is None:
                continue

            if acquired_until >= now:
                if acquired_until < earliest:
                    earliest = acquired_until

                continue

            # The lease has expired, so the job becomes available again
            self._tasks[job.task_id].running_jobs -= 1
            del self._acquired_jobs[job.id]
            job.acquired_until = None
            seq = self._job_seqs[job.id]
            pending = self._pending_jobs.get(job.task_id)
            if pending is None:
                self._pending_jobs[job.task_id] = deque([(seq, job)])
            else:
                entries = sorted([*pending, (seq, job)], key=lambda e: e[0])
                pending.clear()
                pending.extend(entries)

        self._earliest_lease_expiry = earliest

    def _collect_missed_deadlines(self, now: datetime, discarded: list[Job]) -> None:
        # Find the pending jobs whose start deadline has passed (also those that
        # belong to tasks that can't run any more jobs at the moment)
        deadlines = self._deadlines
        missed: dict[str, set[UUID]] = {}
        while deadlines and deadlines[0][0] < now:
            _, _, job = heappop(deadlines)
            if job.id in self._job_seqs and job.id not in self._acquired_jobs:
                missed.setdefault(job.task_id, set()).add(job.id)
                discarded.append(job)

        for task_id, job_ids in missed.items():
            queue = self._pending_jobs[task_id]
            remaining = [entry for entry in queue if entry[1].id not in job_ids]
            if remaining:
                queue.clear()
                queue.extend(remaining)
            else:
                del self._pending_jobs[task_id]

    async def acquire_jobs(
        self, scheduler_id: str, lease_duration: timedelta, limit: int | None = None
    ) -> list[Job]:
        now = datetime.now(UTC)
        if self._acquired_jobs and now > self._earliest_lease_expiry:
            self._requeue_expired_jobs(now)

        jobs: list[Job] = []
        discarded: list[Job] = []
        if self._deadlines and self._deadlines[0][0] < now:
            self._collect_missed_deadlines(now, discarded)

        if not self._pending_jobs and not discarded:
            return jobs

        acquired_until = now + lease_duration
        tasks = self._tasks
        pending_jobs = self._pending_jobs
        acquired_jobs = self._acquired_jobs
        set_attr = object.__setattr__

        # Merge the per-task queues by insertion order, skipping tasks that have no
        # free slots left
        heap: list[tuple[int, str]] = []
        for task_id, queue in pending_jobs.items():
            task = tasks[task_id]
            max_running = task.max_running_jobs
            if max_running is None or task.running_jobs < max_running:
                heap.append((queue[0][0], task_id))

        if len(heap) > 1:
            heapify(heap)

        while heap:
            _, task_id = heap[0]
            queue = pending_jobs[task_id]
            task = tasks[task_id]
            _, job = queue.popleft()
            deadline = job.start_deadline
            if deadline and deadline < now:
                discarded.append(job)
            else:
                jobs.append(job)
                # Bypass the attrs setters, as the values are known to be valid
                set_attr(job, "acquired_by", scheduler_id)
                set_attr(job, "acquired_until", acquired_until)
                acquired_jobs[job.id] = job
                set_attr(task, "running_jobs", task.running_jobs + 1)

            if not queue:
                del pending_jobs[task_id]
                heappop(heap)
            elif (
                task.max_running_jobs is not None
                and task.running_jobs >= task.max_running_jobs
            ):
                heappop(heap)
            elif len(heap) > 1:
                heapreplace(heap, (queue[0][0], task_id))
            else:
                heap[0] = (queue[0][0], task_id)

            if len(jobs) == limit:
                break

        if not jobs and not discarded:
            return jobs

        if jobs:
            if acquired_until < self._earliest_lease_expiry:
                self._earliest_lease_expiry = acquired_until

        # Publish the appropriate events
        publish = self._event_broker.publish
        for job in jobs:
            await publish(JobAcquired.from_job(job, scheduler_id=scheduler_id))

        # Discard the jobs that could not start
        if len(discarded) > 1:
            discarded.sort(key=lambda job: self._job_seqs[job.id])

        for job in discarded:
            result = JobResult(
                job_id=job.id,
                outcome=JobOutcome.missed_start_deadline,
                finished_at=now,
                expires_at=now + job.result_expiration_time,
            )
            await self._release_job(scheduler_id, job, result, False)

        return jobs

    async def release_job(self, scheduler_id: str, job: Job, result: JobResult) -> None:
        await self._release_job(scheduler_id, job, result, True)

    async def _release_job(
        self, scheduler_id: str, job: Job, result: JobResult, check_pending: bool
    ) -> None:
        # Record the job result
        if result.expires_at > result.finished_at:
            self._job_results[result.job_id] = result

        # Decrement the number of running jobs for this task
        if job.acquired_by:
            task = self._tasks[job.task_id]
            object.__setattr__(task, "running_jobs", task.running_jobs - 1)

        # Delete the job
        job = self._jobs_by_id.pop(result.job_id)
        self._job_seqs.pop(job.id, None)
        if self._acquired_jobs.pop(job.id, None) is None and check_pending:
            # The job was still waiting to be acquired
            queue = self._pending_jobs.get(job.task_id)
            if queue:
                for entry in queue:
                    if entry[1] is job:
                        queue.remove(entry)
                        break

                if not queue:
                    del self._pending_jobs[job.task_id]

        # If this was a scheduled job, remove the job from the set of jobs belonging to
        # this schedule
        if job.schedule_id:
            schedule_jobs = self._jobs_by_schedule_id[job.schedule_id]
            schedule_jobs.remove(job)
            if not schedule_jobs:
                del self._jobs_by_schedule_id[job.schedule_id]

        # Notify other schedulers
        await self._event_broker.publish(
            JobReleased.from_result(
                result,
                scheduler_id,
                job.task_id,
                job.schedule_id,
                job.scheduled_fire_time,
            )
        )

    async def get_job_result(self, job_id: UUID) -> JobResult | None:
        return self._job_results.pop(job_id, None)

    async def extend_acquired_schedule_leases(
        self, scheduler_id: str, schedule_ids: set[str], duration: timedelta
    ) -> None:
        acquired_until = datetime.now(UTC) + duration
        for schedule in self._schedules:
            if schedule.acquired_by == scheduler_id and schedule.id in schedule_ids:
                schedule.acquired_until = acquired_until

    async def extend_acquired_job_leases(
        self, scheduler_id: str, job_ids: set[UUID], duration: timedelta
    ) -> None:
        acquired_until = datetime.now(UTC) + duration
        for job_id in job_ids:
            job = self._acquired_jobs.get(job_id)
            if job is not None and job.acquired_by == scheduler_id:
                job.acquired_until = acquired_until
                if acquired_until < self._earliest_lease_expiry:
                    self._earliest_lease_expiry = acquired_until

    async def reap_abandoned_jobs(self, scheduler_id: str) -> None:
        now = datetime.now(UTC)
        for job in list(self._jobs_by_id.values()):
            if job.acquired_by == scheduler_id:
                result = JobResult.from_job(
                    job=job, outcome=JobOutcome.abandoned, finished_at=now
                )
                await self.release_job(job.acquired_by, job, result)

    async def cleanup(self) -> None:
        # Clean up expired job results
        now = datetime.now(UTC)
        expired_job_ids = [
            result.job_id
            for result in self._job_results.values()
            if result.expires_at <= now
        ]
        for job_id in expired_job_ids:
            del self._job_results[job_id]

        # Finish any jobs whose leases have expired
        expired_jobs = [
            job
            for job in self._jobs_by_id.values()
            if job.acquired_until is not None and job.acquired_until < now
        ]
        for job in expired_jobs:
            result = JobResult.from_job(
                job=job, outcome=JobOutcome.abandoned, finished_at=now
            )
            assert job.acquired_by is not None
            await self.release_job(job.acquired_by, job, result)

        # Release any schedules whose leases have expired
        for schedule in self._schedules:
            if schedule.acquired_until is not None and schedule.acquired_until < now:
                schedule.acquired_by = None
                schedule.acquired_until = None
                event = ScheduleUpdated(
                    schedule_id=schedule.id,
                    task_id=schedule.task_id,
                    next_fire_time=schedule.next_fire_time,
                )
                await self._event_broker.publish(event)

        # Clean up finished schedules that have no running jobs
        finished_schedule_ids = [
            schedule_id
            for schedule_id, schedule in self._schedules_by_id.items()
            if schedule.next_fire_time is None
            and schedule_id not in self._jobs_by_schedule_id
        ]
        await self.remove_schedules(finished_schedule_ids, finished=True)
