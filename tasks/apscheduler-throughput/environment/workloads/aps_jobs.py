"""Job functions for the benchmark and the gate (imported by reference)."""

from datetime import datetime, timezone

from apscheduler import current_job

# (tag, job id, schedule id, scheduled fire time, start time, scheduler identity)
RECORDS = []


async def job(tag):
    ctx = current_job.get()
    RECORDS.append((tag, str(ctx.id), ctx.schedule_id, ctx.scheduled_fire_time,
                    datetime.now(timezone.utc)))
    return f'done:{tag}'


async def failing(tag):
    ctx = current_job.get()
    RECORDS.append((tag, str(ctx.id), ctx.schedule_id, ctx.scheduled_fire_time,
                    datetime.now(timezone.utc)))
    raise ValueError(f'fail:{tag}')
