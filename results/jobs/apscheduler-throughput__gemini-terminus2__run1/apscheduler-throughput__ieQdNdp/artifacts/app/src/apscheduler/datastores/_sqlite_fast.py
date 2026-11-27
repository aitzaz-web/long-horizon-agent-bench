from __future__ import annotations

import json
import sqlite3
from pickle import dumps as _pickle_dumps
from collections import defaultdict
from collections.abc import Iterable, Sequence
from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any
from uuid import UUID

from .._enums import CoalescePolicy, ConflictPolicy, JobOutcome
from .._events import (
    Event,
    JobAcquired,
    JobDeserializationFailed,
    JobReleased,
    ScheduleDeserializationFailed,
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
from .._exceptions import (
    ConflictingIdError,
    DeserializationError,
    SerializationError,
    TaskLookupError,
)
from .._structures import Job, JobResult, Schedule, ScheduleResult, Task
from .._utils import _fast_uuid_hex
from ..eventbrokers.local import LocalEventBroker
from ..serializers.pickle import PickleSerializer

_PICKLE4_EMPTY_TUPLE = _pickle_dumps((), 4)
_PICKLE4_EMPTY_DICT = _pickle_dumps({}, 4)

if TYPE_CHECKING:
    from .sqlalchemy import SQLAlchemyDataStore

_ZERO_TD = timedelta()


def _td_to_us(td: timedelta | None) -> int | None:
    if td is None:
        return None
    if not td:
        return 0
    return (td.days * 86400 + td.seconds) * 1_000_000 + td.microseconds


def _us_to_td(val: int | float | None) -> timedelta | None:
    if val is None:
        return None
    if val == 0:
        return _ZERO_TD
    return timedelta(microseconds=val)


def _dt_to_iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt is not None else None


def _iso_to_dt(val: str | None) -> datetime | None:
    return datetime.fromisoformat(val) if val is not None else None


def _ft_out(dt: datetime | None) -> tuple[int | None, int | None]:
    if dt is None:
        return None, None
    ts = int(dt.timestamp() * 1_000_000)
    if dt.tzinfo is UTC:
        return ts, 0
    off = dt.utcoffset()
    return ts, int(off.total_seconds() // 60) if off is not None else 0


def _ft_in(ts: int | None, off: int | None) -> datetime | None:
    if ts is None or off is None:
        return None
    tz = UTC if off == 0 else timezone(timedelta(minutes=off))
    return datetime.fromtimestamp(ts / 1_000_000, tz=tz)


def _meta_out(meta: dict[str, Any]) -> str:
    return "{}" if not meta else json.dumps(meta)


def _meta_in(val: str) -> dict[str, Any]:
    return {} if val == "{}" else json.loads(val)


_DDL_STATEMENTS = (
    "CREATE TABLE IF NOT EXISTS metadata (schema_version INTEGER NOT NULL)",
    "CREATE TABLE IF NOT EXISTS tasks ("
    "id VARCHAR(500) NOT NULL, func VARCHAR(500), job_executor VARCHAR(500) NOT NULL, "
    "max_running_jobs INTEGER, misfire_grace_time BIGINT, metadata JSON NOT NULL, "
    "running_jobs INTEGER DEFAULT 0 NOT NULL, PRIMARY KEY (id))",
    "CREATE TABLE IF NOT EXISTS schedules ("
    "id VARCHAR(500) NOT NULL, task_id VARCHAR(500) NOT NULL, [trigger] BLOB, "
    "args BLOB, kwargs BLOB, paused BOOLEAN DEFAULT 0 NOT NULL, "
    "coalesce VARCHAR(8) NOT NULL, misfire_grace_time BIGINT, max_jitter BIGINT, "
    "job_executor VARCHAR(500) NOT NULL, job_result_expiration_time BIGINT, "
    "metadata JSON NOT NULL, last_fire_time BIGINT, last_fire_time_utcoffset SMALLINT, "
    "next_fire_time BIGINT, next_fire_time_utcoffset SMALLINT, "
    "acquired_by VARCHAR(500), acquired_until VARCHAR(32), PRIMARY KEY (id))",
    "CREATE INDEX IF NOT EXISTS ix_schedules_due ON schedules (next_fire_time) WHERE next_fire_time IS NOT NULL AND paused = 0",
    "CREATE INDEX IF NOT EXISTS ix_schedules_acquired_by ON schedules (acquired_by) WHERE acquired_by IS NOT NULL",
    "CREATE TABLE IF NOT EXISTS jobs ("
    "id CHAR(32) NOT NULL, task_id VARCHAR(500) NOT NULL, args BLOB NOT NULL, "
    "kwargs BLOB NOT NULL, schedule_id VARCHAR(500), scheduled_fire_time VARCHAR(32), "
    "executor VARCHAR(500) NOT NULL, jitter BIGINT, start_deadline VARCHAR(32), "
    "result_expiration_time BIGINT, metadata JSON NOT NULL, "
    "created_at VARCHAR(32) NOT NULL, acquired_by VARCHAR(500), "
    "acquired_until VARCHAR(32), PRIMARY KEY (id))",
    "CREATE INDEX IF NOT EXISTS ix_jobs_unacquired_task_created ON jobs (task_id, created_at) WHERE acquired_until IS NULL",
    "CREATE INDEX IF NOT EXISTS ix_jobs_acquired_by ON jobs (acquired_by) WHERE acquired_by IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS ix_jobs_schedule_id ON jobs (schedule_id) WHERE schedule_id IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS ix_jobs_start_deadline ON jobs (start_deadline) WHERE start_deadline IS NOT NULL AND acquired_until IS NULL",
    "CREATE INDEX IF NOT EXISTS ix_jobs_expired_lease ON jobs (acquired_until) WHERE acquired_until IS NOT NULL",
    "CREATE TABLE IF NOT EXISTS job_results ("
    "job_id CHAR(32) NOT NULL, outcome VARCHAR(22) NOT NULL, started_at VARCHAR(32), "
    "finished_at VARCHAR(32) NOT NULL, expires_at VARCHAR(32) NOT NULL, "
    "exception BLOB, return_value BLOB, PRIMARY KEY (job_id))",
    "CREATE INDEX IF NOT EXISTS ix_job_results_expires_at ON job_results (expires_at)",
)

_TEMP_TRIGGERS = (
    "CREATE TEMP TRIGGER IF NOT EXISTS tr_job_acq "
    "AFTER UPDATE OF acquired_by ON jobs "
    "WHEN OLD.acquired_by IS NULL AND NEW.acquired_by IS NOT NULL "
    "BEGIN UPDATE tasks SET running_jobs = running_jobs + 1 WHERE id = NEW.task_id; END",
    "CREATE TEMP TRIGGER IF NOT EXISTS tr_job_rel "
    "AFTER DELETE ON jobs "
    "WHEN OLD.acquired_by IS NOT NULL "
    "BEGIN UPDATE tasks SET running_jobs = running_jobs - 1 WHERE id = OLD.task_id; END",
    "CREATE TEMP TRIGGER IF NOT EXISTS tr_job_unacq "
    "AFTER UPDATE OF acquired_by ON jobs "
    "WHEN OLD.acquired_by IS NOT NULL AND NEW.acquired_by IS NULL "
    "BEGIN UPDATE tasks SET running_jobs = running_jobs - 1 WHERE id = OLD.task_id; END",
)

_INSERT_JOB_SQL = (
    "INSERT INTO jobs (id, task_id, args, kwargs, schedule_id, scheduled_fire_time, "
    "executor, jitter, start_deadline, result_expiration_time, metadata, created_at, "
    "acquired_by, acquired_until) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)

_ACQUIRE_ONE_JOB_SQL = (
    "UPDATE jobs SET acquired_by = ?, acquired_until = ? "
    "WHERE rowid = ("
    "    SELECT rowid FROM jobs "
    "    WHERE acquired_until IS NULL AND task_id = ? "
    "    ORDER BY created_at LIMIT 1"
    ") "
    "RETURNING id, task_id, args, kwargs, schedule_id, scheduled_fire_time, executor, "
    "jitter, start_deadline, result_expiration_time, metadata, created_at, rowid"
)

_SELECT_UNACQUIRED_TASK_SQL = (
    "SELECT id, task_id, args, kwargs, schedule_id, scheduled_fire_time, executor, "
    "jitter, start_deadline, result_expiration_time, metadata, created_at "
    "FROM jobs WHERE acquired_until IS NULL AND task_id = ? ORDER BY created_at LIMIT ?"
)


class _SQLiteFastBackend:
    __slots__ = (
        "store",
        "db_path",
        "conn",
        "cur",
        "_task_slots",
        "_deadline_count",
        "_acquired_count",
        "_min_lease_until",
        "_acquired_rowids",
    )

    def __init__(self, store: SQLAlchemyDataStore, db_path: str) -> None:
        self.store = store
        self.db_path = db_path
        self.conn: sqlite3.Connection | None = None
        self.cur: sqlite3.Cursor | None = None
        self._task_slots: dict[str, list[Any]] = {}
        self._deadline_count: int = 0
        self._acquired_count: int = 0
        self._min_lease_until: datetime | None = None
        self._acquired_rowids: dict[UUID, int] = {}

    def _close(self) -> None:
        conn = self.conn
        self.conn = None
        self.cur = None
        if conn is not None:
            try:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
            except Exception:
                pass
            if self.db_path != ":memory:":
                try:
                    conn.execute("PRAGMA locking_mode=NORMAL")
                    conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
                except Exception:
                    pass
            try:
                conn.close()
            except Exception:
                pass

    def _sync_state(self) -> None:
        self._acquired_rowids.clear()
        cur = self.cur
        assert cur is not None
        self._task_slots = {
            tid: [max_rj, rj]
            for tid, max_rj, rj in cur.execute(
                "SELECT id, max_running_jobs, running_jobs FROM tasks"
            ).fetchall()
        }
        self._deadline_count = cur.execute(
            "SELECT COUNT(*) FROM jobs WHERE start_deadline IS NOT NULL AND acquired_until IS NULL"
        ).fetchone()[0]
        acq_rows = cur.execute(
            "SELECT acquired_until FROM jobs WHERE acquired_until IS NOT NULL"
        ).fetchall()
        self._acquired_count = len(acq_rows)
        self._min_lease_until = (
            min(datetime.fromisoformat(r[0]) for r in acq_rows) if acq_rows else None
        )

    def start(self, exit_stack: AsyncExitStack) -> None:
        conn = sqlite3.connect(
            self.db_path, isolation_level=None, check_same_thread=False
        )
        self.conn = conn
        self.cur = conn.cursor()
        exit_stack.callback(self._close)

        if self.db_path != ":memory:":
            conn.execute("PRAGMA page_size=1024")
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA locking_mode=EXCLUSIVE")
            conn.execute("PRAGMA wal_autocheckpoint=10000")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA cache_size=-16000")
        conn.execute("PRAGMA busy_timeout=5000")

        conn.execute("BEGIN IMMEDIATE")
        try:
            if self.store.start_from_scratch:
                for tbl in ("job_results", "jobs", "schedules", "tasks", "metadata"):
                    conn.execute(f"DROP TABLE IF EXISTS {tbl}")

            for ddl in _DDL_STATEMENTS:
                conn.execute(ddl)

            row = conn.execute("SELECT schema_version FROM metadata").fetchone()
            if row is None:
                conn.execute("INSERT INTO metadata (schema_version) VALUES (1)")
            elif row[0] > 1:
                raise RuntimeError(
                    f"Unexpected schema version ({row[0]}); "
                    f"only version 1 is supported by this version of APScheduler"
                )
            for trg in _TEMP_TRIGGERS:
                conn.execute(trg)
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise

        self._sync_state()

    async def _publish(self, event: Event) -> None:
        eb = self.store._event_broker
        if type(eb) is LocalEventBroker:
            eb._publish_local_sync(event)
        else:
            await eb.publish(event)

    def _row_to_schedule(self, row: tuple[Any, ...]) -> Schedule:
        serializer = self.store.serializer
        trigger = serializer.deserialize(row[2])
        if type(serializer) is PickleSerializer:
            args = () if row[3] == _PICKLE4_EMPTY_TUPLE else serializer.deserialize(row[3])
            kwargs = {} if row[4] == _PICKLE4_EMPTY_DICT else serializer.deserialize(row[4])
        else:
            args = serializer.deserialize(row[3])
            kwargs = serializer.deserialize(row[4])
        return Schedule._create(
            id=row[0],
            task_id=row[1],
            trigger=trigger,
            args=args,
            kwargs=kwargs,
            paused=bool(row[5]),
            coalesce=CoalescePolicy[row[6]],
            misfire_grace_time=_us_to_td(row[7]),
            max_jitter=_us_to_td(row[8]),
            job_executor=row[9],
            job_result_expiration_time=_us_to_td(row[10]) or _ZERO_TD,
            metadata=_meta_in(row[11]),
            next_fire_time=_ft_in(row[14], row[15]),
            last_fire_time=_ft_in(row[12], row[13]),
            acquired_by=row[16],
            acquired_until=_iso_to_dt(row[17]),
        )

    def _row_to_job(
        self,
        row: tuple[Any, ...],
        *,
        acquired_by: str | None = None,
        acquired_until: datetime | None = None,
        from_full_row: bool = False,
    ) -> Job:
        serializer = self.store.serializer
        if type(serializer) is PickleSerializer:
            b_args, b_kwargs = row[2], row[3]
            args = () if (not b_args or b_args == _PICKLE4_EMPTY_TUPLE) else serializer.deserialize(b_args)
            kwargs = {} if (not b_kwargs or b_kwargs == _PICKLE4_EMPTY_DICT) else serializer.deserialize(b_kwargs)
        else:
            args = serializer.deserialize(row[2]) if row[2] else ()
            kwargs = serializer.deserialize(row[3]) if row[3] else {}
        return Job._create(
            id=_fast_uuid_hex(row[0]),
            task_id=row[1],
            args=args,
            kwargs=kwargs,
            schedule_id=row[4],
            scheduled_fire_time=_iso_to_dt(row[5]),
            executor=row[6],
            jitter=_us_to_td(row[7]) or _ZERO_TD,
            start_deadline=_iso_to_dt(row[8]),
            result_expiration_time=_us_to_td(row[9]) or _ZERO_TD,
            metadata=_meta_in(row[10]),
            created_at=datetime.fromisoformat(row[11]),
            acquired_by=row[12] if from_full_row else acquired_by,
            acquired_until=_iso_to_dt(row[13]) if from_full_row else acquired_until,
        )

    async def add_task(self, task: Task) -> None:
        cur = self.cur
        conn = self.conn
        assert cur is not None and conn is not None
        mgt = _td_to_us(task.misfire_grace_time)
        meta = _meta_out(task.metadata)
        updated = False
        cur.execute("BEGIN IMMEDIATE")
        try:
            try:
                cur.execute(
                    "INSERT INTO tasks (id, func, job_executor, max_running_jobs, "
                    "misfire_grace_time, metadata, running_jobs) VALUES (?, ?, ?, ?, ?, ?, 0)",
                    (task.id, task.func, task.job_executor, task.max_running_jobs, mgt, meta),
                )
            except sqlite3.IntegrityError:
                cur.execute(
                    "UPDATE tasks SET func=?, job_executor=?, max_running_jobs=?, "
                    "misfire_grace_time=?, metadata=? WHERE id=?",
                    (task.func, task.job_executor, task.max_running_jobs, mgt, meta, task.id),
                )
                updated = True
            cur.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise

        if updated:
            slot = self._task_slots.get(task.id)
            if slot is not None:
                slot[0] = task.max_running_jobs
            else:
                self._sync_state()
            await self._publish(TaskUpdated(task_id=task.id))
        else:
            self._task_slots[task.id] = [task.max_running_jobs, 0]
            await self._publish(TaskAdded(task_id=task.id))

    async def remove_task(self, task_id: str) -> None:
        cur = self.cur
        assert cur is not None
        cur.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        if cur.rowcount == 0:
            raise TaskLookupError(task_id)
        self._task_slots.pop(task_id, None)
        await self._publish(TaskRemoved(task_id=task_id))

    async def get_task(self, task_id: str) -> Task:
        cur = self.cur
        assert cur is not None
        row = cur.execute(
            "SELECT id, func, job_executor, max_running_jobs, misfire_grace_time, "
            "metadata, running_jobs FROM tasks WHERE id = ?",
            (task_id,),
        ).fetchone()
        if row is None:
            raise TaskLookupError(task_id)
        return Task(
            id=row[0],
            func=row[1],
            job_executor=row[2],
            max_running_jobs=row[3],
            misfire_grace_time=_us_to_td(row[4]),
            metadata=_meta_in(row[5]),
            running_jobs=row[6],
        )

    async def get_tasks(self) -> list[Task]:
        cur = self.cur
        assert cur is not None
        rows = cur.execute(
            "SELECT id, func, job_executor, max_running_jobs, misfire_grace_time, "
            "metadata, running_jobs FROM tasks ORDER BY id"
        ).fetchall()
        return [
            Task(
                id=row[0],
                func=row[1],
                job_executor=row[2],
                max_running_jobs=row[3],
                misfire_grace_time=_us_to_td(row[4]),
                metadata=_meta_in(row[5]),
                running_jobs=row[6],
            )
            for row in rows
        ]

    def _add_schedule_sync(
        self, schedule: Schedule, conflict_policy: ConflictPolicy
    ) -> None:
        cur = self.cur
        assert cur is not None
        serializer = self.store.serializer
        trig_b = serializer.serialize(schedule.trigger)
        if type(serializer) is PickleSerializer and serializer.protocol == 4:
            args_b = _PICKLE4_EMPTY_TUPLE if (not schedule.args and type(schedule.args) is tuple) else serializer.serialize(schedule.args)
            kwargs_b = _PICKLE4_EMPTY_DICT if (not schedule.kwargs and type(schedule.kwargs) is dict) else serializer.serialize(schedule.kwargs)
        else:
            args_b = serializer.serialize(schedule.args)
            kwargs_b = serializer.serialize(schedule.kwargs)
        lft, lft_off = _ft_out(schedule.last_fire_time)
        nft, nft_off = _ft_out(schedule.next_fire_time)
        acq_by = schedule.acquired_by if schedule.acquired_by else None
        acq_until = _dt_to_iso(schedule.acquired_until) if acq_by else None
        mgt = _td_to_us(schedule.misfire_grace_time)
        mj = _td_to_us(schedule.max_jitter)
        jret = _td_to_us(schedule.job_result_expiration_time)
        meta = _meta_out(schedule.metadata)
        paused = 1 if schedule.paused else 0
        coal = schedule.coalesce.name
        pub_sync = self.store._event_broker._publish_local_sync  # type: ignore[attr-defined]
        try:
            cur.execute(
                "INSERT INTO schedules (id, task_id, [trigger], args, kwargs, paused, "
                "coalesce, misfire_grace_time, max_jitter, job_executor, "
                "job_result_expiration_time, metadata, last_fire_time, "
                "last_fire_time_utcoffset, next_fire_time, next_fire_time_utcoffset, "
                "acquired_by, acquired_until) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    schedule.id,
                    schedule.task_id,
                    trig_b,
                    args_b,
                    kwargs_b,
                    paused,
                    coal,
                    mgt,
                    mj,
                    schedule.job_executor,
                    jret,
                    meta,
                    lft,
                    lft_off,
                    nft,
                    nft_off,
                    acq_by,
                    acq_until,
                ),
            )
        except sqlite3.IntegrityError:
            if conflict_policy is ConflictPolicy.exception:
                raise ConflictingIdError(schedule.id) from None
            elif conflict_policy is ConflictPolicy.replace:
                cur.execute(
                    "UPDATE schedules SET task_id=?, [trigger]=?, args=?, kwargs=?, "
                    "paused=?, coalesce=?, misfire_grace_time=?, max_jitter=?, "
                    "job_executor=?, job_result_expiration_time=?, metadata=?, "
                    "last_fire_time=?, last_fire_time_utcoffset=?, next_fire_time=?, "
                    "next_fire_time_utcoffset=?, acquired_by=?, acquired_until=? "
                    "WHERE id=?",
                    (
                        schedule.task_id,
                        trig_b,
                        args_b,
                        kwargs_b,
                        paused,
                        coal,
                        mgt,
                        mj,
                        schedule.job_executor,
                        jret,
                        meta,
                        lft,
                        lft_off,
                        nft,
                        nft_off,
                        acq_by,
                        acq_until,
                        schedule.id,
                    ),
                )
                pub_sync(
                    _make_schedule_updated(
                        schedule.id, schedule.task_id, schedule.next_fire_time
                    )
                )
                return
            else:
                return
        pub_sync(
            _make_schedule_added(
                schedule.id, schedule.task_id, schedule.next_fire_time
            )
        )

    async def add_schedule(
        self, schedule: Schedule, conflict_policy: ConflictPolicy
    ) -> None:
        cur = self.cur
        conn = self.conn
        assert cur is not None and conn is not None
        serializer = self.store.serializer
        trig_b = serializer.serialize(schedule.trigger)
        if type(serializer) is PickleSerializer and serializer.protocol == 4:
            args_b = _PICKLE4_EMPTY_TUPLE if (not schedule.args and type(schedule.args) is tuple) else serializer.serialize(schedule.args)
            kwargs_b = _PICKLE4_EMPTY_DICT if (not schedule.kwargs and type(schedule.kwargs) is dict) else serializer.serialize(schedule.kwargs)
        else:
            args_b = serializer.serialize(schedule.args)
            kwargs_b = serializer.serialize(schedule.kwargs)
        lft, lft_off = _ft_out(schedule.last_fire_time)
        nft, nft_off = _ft_out(schedule.next_fire_time)
        acq_by = schedule.acquired_by if schedule.acquired_by else None
        acq_until = _dt_to_iso(schedule.acquired_until) if acq_by else None
        mgt = _td_to_us(schedule.misfire_grace_time)
        mj = _td_to_us(schedule.max_jitter)
        jret = _td_to_us(schedule.job_result_expiration_time)
        meta = _meta_out(schedule.metadata)
        paused = 1 if schedule.paused else 0
        coal = schedule.coalesce.name

        try:
            cur.execute(
                "INSERT INTO schedules (id, task_id, [trigger], args, kwargs, paused, "
                "coalesce, misfire_grace_time, max_jitter, job_executor, "
                "job_result_expiration_time, metadata, last_fire_time, "
                "last_fire_time_utcoffset, next_fire_time, next_fire_time_utcoffset, "
                "acquired_by, acquired_until) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    schedule.id,
                    schedule.task_id,
                    trig_b,
                    args_b,
                    kwargs_b,
                    paused,
                    coal,
                    mgt,
                    mj,
                    schedule.job_executor,
                    jret,
                    meta,
                    lft,
                    lft_off,
                    nft,
                    nft_off,
                    acq_by,
                    acq_until,
                ),
            )
        except sqlite3.IntegrityError:
            if conflict_policy is ConflictPolicy.exception:
                raise ConflictingIdError(schedule.id) from None
            elif conflict_policy is ConflictPolicy.replace:
                cur.execute(
                    "UPDATE schedules SET task_id=?, [trigger]=?, args=?, kwargs=?, "
                    "paused=?, coalesce=?, misfire_grace_time=?, max_jitter=?, "
                    "job_executor=?, job_result_expiration_time=?, metadata=?, "
                    "last_fire_time=?, last_fire_time_utcoffset=?, next_fire_time=?, "
                    "next_fire_time_utcoffset=?, acquired_by=?, acquired_until=? "
                    "WHERE id=?",
                    (
                        schedule.task_id,
                        trig_b,
                        args_b,
                        kwargs_b,
                        paused,
                        coal,
                        mgt,
                        mj,
                        schedule.job_executor,
                        jret,
                        meta,
                        lft,
                        lft_off,
                        nft,
                        nft_off,
                        acq_by,
                        acq_until,
                        schedule.id,
                    ),
                )
                await self._publish(
                    _make_schedule_updated(
                        schedule.id, schedule.task_id, schedule.next_fire_time
                    )
                )
                return
            else:
                return

        await self._publish(
            _make_schedule_added(
                schedule.id, schedule.task_id, schedule.next_fire_time
            )
        )

    async def remove_schedules(self, ids: Iterable[str]) -> None:
        id_list = list(ids)
        if not id_list:
            return
        cur = self.cur
        assert cur is not None
        placeholders = ",".join("?" * len(id_list))
        removed = cur.execute(
            f"DELETE FROM schedules WHERE id IN ({placeholders}) RETURNING id, task_id",
            id_list,
        ).fetchall()

        for sid, tid in removed:
            await self._publish(
                ScheduleRemoved(schedule_id=sid, task_id=tid, finished=False)
            )

    async def get_schedules(self, ids: set[str] | None = None) -> list[Schedule]:
        cur = self.cur
        assert cur is not None
        if ids:
            id_list = list(ids)
            placeholders = ",".join("?" * len(id_list))
            rows = cur.execute(
                f"SELECT id, task_id, [trigger], args, kwargs, paused, coalesce, "
                f"misfire_grace_time, max_jitter, job_executor, job_result_expiration_time, "
                f"metadata, last_fire_time, last_fire_time_utcoffset, next_fire_time, "
                f"next_fire_time_utcoffset, acquired_by, acquired_until "
                f"FROM schedules WHERE id IN ({placeholders}) ORDER BY id",
                id_list,
            ).fetchall()
        else:
            rows = cur.execute(
                "SELECT id, task_id, [trigger], args, kwargs, paused, coalesce, "
                "misfire_grace_time, max_jitter, job_executor, job_result_expiration_time, "
                "metadata, last_fire_time, last_fire_time_utcoffset, next_fire_time, "
                "next_fire_time_utcoffset, acquired_by, acquired_until "
                "FROM schedules ORDER BY id"
            ).fetchall()

        schedules: list[Schedule] = []
        for row in rows:
            try:
                schedules.append(self._row_to_schedule(row))
            except (DeserializationError, SerializationError) as exc:
                await self._publish(
                    ScheduleDeserializationFailed(schedule_id=row[0], exception=exc)
                )
        return schedules

    async def acquire_schedules(
        self, scheduler_id: str, lease_duration: timedelta, limit: int
    ) -> list[Schedule]:
        cur = self.cur
        assert cur is not None
        now = datetime.now(UTC)
        now_ts = int(now.timestamp() * 1_000_000)
        now_iso = now.isoformat()
        acq_iso = (now + lease_duration).isoformat()
        rows = cur.execute(
            "UPDATE schedules SET acquired_by = ?, acquired_until = ? "
            "WHERE rowid IN ("
            "    SELECT rowid FROM schedules "
            "    WHERE next_fire_time IS NOT NULL "
            "      AND next_fire_time <= ? "
            "      AND paused = 0 "
            "      AND (acquired_by = ? OR acquired_until IS NULL OR acquired_until < ?) "
            "    ORDER BY next_fire_time "
            "    LIMIT ?"
            ") "
            "RETURNING id, task_id, [trigger], args, kwargs, paused, coalesce, "
            "misfire_grace_time, max_jitter, job_executor, job_result_expiration_time, "
            "metadata, last_fire_time, last_fire_time_utcoffset, next_fire_time, "
            "next_fire_time_utcoffset, acquired_by, acquired_until",
            (scheduler_id, acq_iso, now_ts, scheduler_id, now_iso, limit),
        ).fetchall()

        if not rows:
            return []

        schedules: list[Schedule] = []
        for row in rows:
            try:
                schedules.append(self._row_to_schedule(row))
            except (DeserializationError, SerializationError) as exc:
                await self._publish(
                    ScheduleDeserializationFailed(schedule_id=row[0], exception=exc)
                )
        if len(schedules) > 1:
            schedules.sort()
        return schedules

    async def release_schedules(
        self, scheduler_id: str, results: Sequence[ScheduleResult]
    ) -> None:
        if not results:
            return
        cur = self.cur
        conn = self.conn
        assert cur is not None and conn is not None
        serializer = self.store.serializer
        update_rows: list[tuple[Any, ...]] = []
        update_events: list[ScheduleUpdated] = []
        finished_ids: list[str] = []
        task_ids: dict[str, str] = {}

        for res in results:
            task_ids[res.schedule_id] = res.task_id
            try:
                trig_b = serializer.serialize(res.trigger)
            except SerializationError:
                self.store._logger.exception(
                    "Error serializing trigger for schedule %r – removing from data store",
                    res.schedule_id,
                )
                finished_ids.append(res.schedule_id)
                continue

            lft, lft_off = _ft_out(res.last_fire_time)
            nft, nft_off = _ft_out(res.next_fire_time)
            update_rows.append(
                (trig_b, lft, lft_off, nft, nft_off, res.schedule_id, scheduler_id)
            )
            update_events.append(
                _make_schedule_updated(
                    res.schedule_id, res.task_id, res.next_fire_time
                )
            )

        if len(update_rows) == 1 and not finished_ids:
            cur.execute(
                "UPDATE schedules SET [trigger]=?, last_fire_time=?, "
                "last_fire_time_utcoffset=?, next_fire_time=?, "
                "next_fire_time_utcoffset=?, acquired_by=NULL, acquired_until=NULL "
                "WHERE id=? AND acquired_by=?",
                update_rows[0],
            )
        else:
            cur.execute("BEGIN IMMEDIATE")
            try:
                if update_rows:
                    cur.executemany(
                        "UPDATE schedules SET [trigger]=?, last_fire_time=?, "
                        "last_fire_time_utcoffset=?, next_fire_time=?, "
                        "next_fire_time_utcoffset=?, acquired_by=NULL, acquired_until=NULL "
                        "WHERE id=? AND acquired_by=?",
                        update_rows,
                    )
                if finished_ids:
                    placeholders = ",".join("?" * len(finished_ids))
                    cur.execute(
                        f"DELETE FROM schedules WHERE id IN ({placeholders})",
                        finished_ids,
                    )
                cur.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

        eb = self.store._event_broker
        if type(eb) is LocalEventBroker:
            pub_sync = eb._publish_local_sync
            for ev in update_events:
                pub_sync(ev)
            for sid in finished_ids:
                pub_sync(ScheduleRemoved(schedule_id=sid, task_id=task_ids[sid], finished=True))
        else:
            for ev in update_events:
                await eb.publish(ev)
            for sid in finished_ids:
                await eb.publish(
                    ScheduleRemoved(schedule_id=sid, task_id=task_ids[sid], finished=True)
                )

    async def get_next_schedule_run_time(self) -> datetime | None:
        cur = self.cur
        assert cur is not None
        row = cur.execute(
            "SELECT next_fire_time, next_fire_time_utcoffset FROM schedules "
            "WHERE next_fire_time IS NOT NULL AND paused = 0 AND acquired_by IS NULL "
            "ORDER BY next_fire_time LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        return _ft_in(row[0], row[1])

    def _job_to_row(self, job: Job) -> tuple[Any, ...]:
        serializer = self.store.serializer
        acq_by = job.acquired_by if job.acquired_by else None
        acq_until = _dt_to_iso(job.acquired_until) if acq_by else None
        if type(serializer) is PickleSerializer and serializer.protocol == 4:
            args_b = _PICKLE4_EMPTY_TUPLE if (not job.args and type(job.args) is tuple) else serializer.serialize(job.args)
            kwargs_b = _PICKLE4_EMPTY_DICT if (not job.kwargs and type(job.kwargs) is dict) else serializer.serialize(job.kwargs)
        else:
            args_b = serializer.serialize(job.args)
            kwargs_b = serializer.serialize(job.kwargs)
        return (
            job.id.hex,
            job.task_id,
            args_b,
            kwargs_b,
            job.schedule_id,
            _dt_to_iso(job.scheduled_fire_time),
            job.executor,
            _td_to_us(job.jitter),
            _dt_to_iso(job.start_deadline),
            _td_to_us(job.result_expiration_time),
            _meta_out(job.metadata),
            job.created_at.isoformat(),
            acq_by,
            acq_until,
        )

    def _add_job_sync(self, job: Job) -> None:
        cur = self.cur
        assert cur is not None
        cur.execute(_INSERT_JOB_SQL, self._job_to_row(job))
        if job.acquired_by and job.acquired_until is not None:
            self._acquired_count += 1
            if self._min_lease_until is None or job.acquired_until < self._min_lease_until:
                self._min_lease_until = job.acquired_until
        elif job.start_deadline is not None:
            self._deadline_count += 1
        self.store._event_broker._publish_local_sync(  # type: ignore[attr-defined]
            _make_job_added(job.id, job.task_id, job.schedule_id, job.created_at)
        )

    def _acquire_jobs_sync(
        self, scheduler_id: str, lease_duration: timedelta, limit: int
    ) -> list[Job] | None:
        if limit <= 0:
            return []
        cur = self.cur
        assert cur is not None
        now = datetime.now(UTC)
        if self._deadline_count == 0 and (
            self._acquired_count == 0
            or (self._min_lease_until is not None and self._min_lease_until >= now)
        ):
            eligible: list[tuple[str, int]] = []
            for tid, slot in self._task_slots.items():
                max_rj, rj = slot[0], slot[1]
                if max_rj is None:
                    eligible.append((tid, limit))
                elif rj < max_rj:
                    sl = max_rj - rj
                    eligible.append((tid, sl if sl < limit else limit))
            if not eligible:
                return []
            if len(eligible) == 1 and eligible[0][1] == 1:
                tid = eligible[0][0]
                acquired_until = now + lease_duration
                row = cur.execute(
                    _ACQUIRE_ONE_JOB_SQL, (scheduler_id, acquired_until.isoformat(), tid)
                ).fetchone()
                if row is None:
                    return []
                try:
                    job = self._row_to_job(
                        row, acquired_by=scheduler_id, acquired_until=acquired_until
                    )
                except DeserializationError as exc:
                    conn = self.conn
                    assert conn is not None
                    jid = _fast_uuid_hex(row[0])
                    exp_at = now + (_us_to_td(row[9]) or _ZERO_TD)
                    res = JobResult(
                        job_id=jid,
                        outcome=JobOutcome.deserialization_failed,
                        finished_at=now,
                        expires_at=exp_at,
                        exception=exc,
                    )
                    cur.execute("BEGIN IMMEDIATE")
                    try:
                        ev_fail = self._release_job_in_tx(
                            cur, res, scheduler_id, tid, row[4], _iso_to_dt(row[5])
                        )
                        cur.execute("COMMIT")
                    except BaseException:
                        if conn.in_transaction:
                            conn.execute("ROLLBACK")
                        raise
                    self._sync_state()
                    self.store._event_broker._publish_local_sync(ev_fail)  # type: ignore[attr-defined]
                    return self._acquire_jobs_sync(scheduler_id, lease_duration, limit)

                self._acquired_rowids[job.id] = row[12]
                self._task_slots[tid][1] += 1
                self._acquired_count += 1
                if (
                    self._min_lease_until is None
                    or acquired_until < self._min_lease_until
                ):
                    self._min_lease_until = acquired_until
                self.store._event_broker._publish_local_sync(  # type: ignore[attr-defined]
                    _make_job_acquired(now, job, scheduler_id)
                )
                return [job]
        return None

    def _release_job_sync(self, scheduler_id: str, job: Job, result: JobResult) -> None:
        cur = self.cur
        conn = self.conn
        assert cur is not None and conn is not None
        rid = self._acquired_rowids.pop(result.job_id, None)
        if result.expires_at <= result.finished_at:
            if rid is not None:
                cur.execute("DELETE FROM jobs WHERE rowid = ?", (rid,))
            else:
                cur.execute("DELETE FROM jobs WHERE id = ?", (result.job_id.hex,))
            event = JobReleased.from_result(
                result, scheduler_id, job.task_id, job.schedule_id, job.scheduled_fire_time
            )
        else:
            cur.execute("BEGIN IMMEDIATE")
            try:
                event = self._release_job_in_tx(
                    cur,
                    result,
                    scheduler_id,
                    job.task_id,
                    job.schedule_id,
                    job.scheduled_fire_time,
                )
                cur.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        if job.acquired_by:
            slot = self._task_slots.get(job.task_id)
            if slot is not None:
                slot[1] -= 1
            self._acquired_count -= 1
            if self._acquired_count <= 0:
                self._acquired_count = 0
                self._min_lease_until = None
        elif job.start_deadline is not None and self._deadline_count > 0:
            self._deadline_count -= 1
        self.store._event_broker._publish_local_sync(event)  # type: ignore[attr-defined]

    async def add_job(self, job: Job) -> None:
        cur = self.cur
        assert cur is not None
        row = self._job_to_row(job)
        cur.execute(_INSERT_JOB_SQL, row)
        if job.acquired_by and job.acquired_until is not None:
            self._acquired_count += 1
            if self._min_lease_until is None or job.acquired_until < self._min_lease_until:
                self._min_lease_until = job.acquired_until
        elif job.start_deadline is not None:
            self._deadline_count += 1

        ev = _make_job_added(job.id, job.task_id, job.schedule_id, job.created_at)
        eb = self.store._event_broker
        if type(eb) is LocalEventBroker:
            eb._publish_local_sync(ev)
        else:
            await eb.publish(ev)

    async def _add_jobs(self, jobs: Sequence[Job]) -> None:
        if not jobs:
            return
        cur = self.cur
        conn = self.conn
        assert cur is not None and conn is not None
        serializer = self.store.serializer
        is_p4 = type(serializer) is PickleSerializer and serializer.protocol == 4
        last_args_obj: object = object()
        last_args_b = b""
        last_kwargs_obj: object = object()
        last_kwargs_b = b""
        rows: list[tuple[Any, ...]] = []
        for j in jobs:
            if j.args is last_args_obj:
                args_b = last_args_b
            else:
                last_args_obj = j.args
                args_b = _PICKLE4_EMPTY_TUPLE if (is_p4 and not j.args and type(j.args) is tuple) else serializer.serialize(j.args)
                last_args_b = args_b
            if j.kwargs is last_kwargs_obj:
                kwargs_b = last_kwargs_b
            else:
                last_kwargs_obj = j.kwargs
                kwargs_b = _PICKLE4_EMPTY_DICT if (is_p4 and not j.kwargs and type(j.kwargs) is dict) else serializer.serialize(j.kwargs)
                last_kwargs_b = kwargs_b
            acq_by = j.acquired_by if j.acquired_by else None
            rows.append((
                j.id.hex,
                j.task_id,
                args_b,
                kwargs_b,
                j.schedule_id,
                _dt_to_iso(j.scheduled_fire_time),
                j.executor,
                _td_to_us(j.jitter),
                _dt_to_iso(j.start_deadline),
                _td_to_us(j.result_expiration_time),
                _meta_out(j.metadata),
                j.created_at.isoformat(),
                acq_by,
                _dt_to_iso(j.acquired_until) if acq_by else None,
            ))
        if len(rows) == 1:
            cur.execute(_INSERT_JOB_SQL, rows[0])
        else:
            cur.execute("BEGIN IMMEDIATE")
            try:
                cur.executemany(_INSERT_JOB_SQL, rows)
                cur.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

        dl_inc = 0
        for j in jobs:
            if j.start_deadline is not None and not j.acquired_by:
                dl_inc += 1
        if dl_inc:
            self._deadline_count += dl_inc

        eb = self.store._event_broker
        if type(eb) is LocalEventBroker:
            pub_sync = eb._publish_local_sync
            for job in jobs:
                pub_sync(_make_job_added(job.id, job.task_id, job.schedule_id, job.created_at))
        else:
            for job in jobs:
                await eb.publish(_make_job_added(job.id, job.task_id, job.schedule_id, job.created_at))

    async def get_jobs(self, ids: Iterable[UUID] | None = None) -> list[Job]:
        cur = self.cur
        assert cur is not None
        if ids:
            hex_ids = [jid.hex for jid in ids]
            if not hex_ids:
                return []
            placeholders = ",".join("?" * len(hex_ids))
            rows = cur.execute(
                f"SELECT id, task_id, args, kwargs, schedule_id, scheduled_fire_time, "
                f"executor, jitter, start_deadline, result_expiration_time, metadata, "
                f"created_at, acquired_by, acquired_until "
                f"FROM jobs WHERE id IN ({placeholders}) ORDER BY id",
                hex_ids,
            ).fetchall()
        else:
            rows = cur.execute(
                "SELECT id, task_id, args, kwargs, schedule_id, scheduled_fire_time, "
                "executor, jitter, start_deadline, result_expiration_time, metadata, "
                "created_at, acquired_by, acquired_until FROM jobs ORDER BY id"
            ).fetchall()

        jobs: list[Job] = []
        for row in rows:
            try:
                jobs.append(self._row_to_job(row, from_full_row=True))
            except (DeserializationError, SerializationError) as exc:
                await self._publish(
                    JobDeserializationFailed(
                        job_id=_fast_uuid_hex(row[0]), exception=exc
                    )
                )
        return jobs

    def _release_job_in_tx(
        self,
        cur: sqlite3.Cursor,
        result: JobResult,
        scheduler_id: str,
        task_id: str,
        schedule_id: str | None,
        scheduled_fire_time: datetime | None,
    ) -> JobReleased:
        if result.expires_at > result.finished_at:
            serializer = self.store.serializer
            exc_b = (
                serializer.serialize(result.exception)
                if result.outcome is JobOutcome.error
                else None
            )
            ret_b = (
                serializer.serialize(result.return_value)
                if result.outcome is JobOutcome.success
                else None
            )
            cur.execute(
                "INSERT INTO job_results (job_id, outcome, started_at, finished_at, "
                "expires_at, exception, return_value) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    result.job_id.hex,
                    result.outcome.name,
                    _dt_to_iso(result.started_at),
                    result.finished_at.isoformat(),
                    result.expires_at.isoformat(),
                    exc_b,
                    ret_b,
                ),
            )

        cur.execute("DELETE FROM jobs WHERE id = ?", (result.job_id.hex,))
        return JobReleased.from_result(
            result, scheduler_id, task_id, schedule_id, scheduled_fire_time
        )

    async def acquire_jobs(
        self, scheduler_id: str, lease_duration: timedelta, limit: int | None = None
    ) -> list[Job]:
        if limit == 0:
            return []
        cur = self.cur
        conn = self.conn
        assert cur is not None and conn is not None
        now = datetime.now(UTC)
        acquired_until = now + lease_duration
        acq_iso = acquired_until.isoformat()

        if self._deadline_count == 0 and (
            self._acquired_count == 0
            or (self._min_lease_until is not None and self._min_lease_until >= now)
        ):
            eligible: list[tuple[str, int | None]] = []
            for tid, slot in self._task_slots.items():
                max_rj, rj = slot[0], slot[1]
                if max_rj is None:
                    eligible.append((tid, limit))
                elif rj < max_rj:
                    sl = max_rj - rj
                    eligible.append((tid, sl if limit is None else min(sl, limit)))

            if not eligible:
                return []

            if len(eligible) == 1 and eligible[0][1] == 1:
                tid = eligible[0][0]
                row = cur.execute(
                    _ACQUIRE_ONE_JOB_SQL, (scheduler_id, acq_iso, tid)
                ).fetchone()
                if row is None:
                    return []
                try:
                    job = self._row_to_job(
                        row, acquired_by=scheduler_id, acquired_until=acquired_until
                    )
                except DeserializationError as exc:
                    jid = _fast_uuid_hex(row[0])
                    exp_at = now + (_us_to_td(row[9]) or _ZERO_TD)
                    res = JobResult(
                        job_id=jid,
                        outcome=JobOutcome.deserialization_failed,
                        finished_at=now,
                        expires_at=exp_at,
                        exception=exc,
                    )
                    cur.execute("BEGIN IMMEDIATE")
                    try:
                        ev_fail = self._release_job_in_tx(
                            cur, res, scheduler_id, tid, row[4], _iso_to_dt(row[5])
                        )
                        cur.execute("COMMIT")
                    except BaseException:
                        if conn.in_transaction:
                            conn.execute("ROLLBACK")
                        raise
                    self._sync_state()
                    await self._publish(ev_fail)
                    return await self.acquire_jobs(scheduler_id, lease_duration, limit)

                self._acquired_rowids[job.id] = row[12]
                self._task_slots[tid][1] += 1
                self._acquired_count += 1
                if (
                    self._min_lease_until is None
                    or acquired_until < self._min_lease_until
                ):
                    self._min_lease_until = acquired_until

                ev = _make_job_acquired(now, job, scheduler_id)
                eb = self.store._event_broker
                if type(eb) is LocalEventBroker:
                    eb._publish_local_sync(ev)
                else:
                    await eb.publish(ev)
                return [job]

        now_iso = now.isoformat()
        events: list[JobAcquired | JobReleased] = []
        acquired_jobs: list[Job] = []

        cur.execute("BEGIN IMMEDIATE")
        try:
            if self._acquired_count > 0 and (
                self._min_lease_until is None or self._min_lease_until < now
            ):
                expired_leases = cur.execute(
                    "SELECT id FROM jobs "
                    "WHERE acquired_until IS NOT NULL AND acquired_until < ?",
                    (now_iso,),
                ).fetchall()
                if expired_leases:
                    cur.executemany(
                        "UPDATE jobs SET acquired_by = NULL, acquired_until = NULL WHERE id = ?",
                        expired_leases,
                    )

            if self._deadline_count > 0:
                deadline_rows = cur.execute(
                    "SELECT id, task_id, args, kwargs, schedule_id, scheduled_fire_time, "
                    "result_expiration_time, start_deadline FROM jobs "
                    "WHERE start_deadline IS NOT NULL AND acquired_until IS NULL "
                    "ORDER BY created_at"
                ).fetchall()
                if deadline_rows:
                    serializer = self.store.serializer
                    for (
                        jhex,
                        tid,
                        args_b,
                        kwargs_b,
                        sid,
                        sft_iso,
                        ret_us,
                        dl_iso,
                    ) in deadline_rows:
                        if datetime.fromisoformat(dl_iso) >= now:
                            continue
                        jid = _fast_uuid_hex(jhex)
                        sft = _iso_to_dt(sft_iso)
                        exp_at = now + (_us_to_td(ret_us) or _ZERO_TD)
                        try:
                            if args_b:
                                serializer.deserialize(args_b)
                            if kwargs_b:
                                serializer.deserialize(kwargs_b)
                        except DeserializationError as exc:
                            res = JobResult(
                                job_id=jid,
                                outcome=JobOutcome.deserialization_failed,
                                finished_at=now,
                                expires_at=exp_at,
                                exception=exc,
                            )
                        else:
                            res = JobResult(
                                job_id=jid,
                                outcome=JobOutcome.missed_start_deadline,
                                finished_at=now,
                                expires_at=exp_at,
                            )
                        events.append(
                            self._release_job_in_tx(cur, res, scheduler_id, tid, sid, sft)
                        )

            task_rows = cur.execute(
                "SELECT id, max_running_jobs, running_jobs FROM tasks "
                "WHERE max_running_jobs IS NULL OR running_jobs < max_running_jobs"
            ).fetchall()

            if task_rows:
                slots_left: dict[str, int | None] = {
                    tid: (None if max_rj is None else max_rj - rj)
                    for tid, max_rj, rj in task_rows
                }

                while True:
                    rem_global = None if limit is None else limit - len(acquired_jobs)
                    if rem_global is not None and rem_global <= 0:
                        break

                    active_tasks = [
                        (tid, sl)
                        for tid, sl in slots_left.items()
                        if sl is None or sl > 0
                    ]
                    if not active_tasks:
                        break

                    cand_rows: list[tuple[Any, ...]] = []
                    for tid, sl in active_tasks:
                        fetch_lim = (
                            rem_global
                            if sl is None
                            else (sl if rem_global is None else min(sl, rem_global))
                        )
                        cand_rows.extend(
                            cur.execute(
                                _SELECT_UNACQUIRED_TASK_SQL,
                                (tid, -1 if fetch_lim is None else fetch_lim),
                            ).fetchall()
                        )
                    if len(active_tasks) > 1 and len(cand_rows) > 1:
                        cand_rows.sort(key=lambda r: r[11])

                    if not cand_rows:
                        break

                    had_deser_failure = False
                    for row in cand_rows:
                        if limit is not None and len(acquired_jobs) >= limit:
                            break
                        tid = row[1]
                        sl = slots_left[tid]
                        if sl is not None and sl <= 0:
                            continue
                        try:
                            job = self._row_to_job(
                                row,
                                acquired_by=scheduler_id,
                                acquired_until=acquired_until,
                            )
                        except DeserializationError as exc:
                            had_deser_failure = True
                            jid = _fast_uuid_hex(row[0])
                            exp_at = now + (_us_to_td(row[9]) or _ZERO_TD)
                            res = JobResult(
                                job_id=jid,
                                outcome=JobOutcome.deserialization_failed,
                                finished_at=now,
                                expires_at=exp_at,
                                exception=exc,
                            )
                            events.append(
                                self._release_job_in_tx(
                                    cur, res, scheduler_id, tid, row[4], _iso_to_dt(row[5])
                                )
                            )
                            continue

                        if sl is not None:
                            slots_left[tid] = sl - 1
                        acquired_jobs.append(job)
                        events.append(
                            _make_job_acquired(now, job, scheduler_id)
                        )

                    if not had_deser_failure:
                        break

                if acquired_jobs:
                    cur.executemany(
                        "UPDATE jobs SET acquired_by = ?, acquired_until = ? WHERE id = ?",
                        [(scheduler_id, acq_iso, j.id.hex) for j in acquired_jobs],
                    )

            cur.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise

        self._sync_state()

        if events:
            eb = self.store._event_broker
            if type(eb) is LocalEventBroker:
                pub_sync = eb._publish_local_sync
                for ev in events:
                    pub_sync(ev)
            else:
                for ev in events:
                    await eb.publish(ev)

        return acquired_jobs

    async def release_job(self, scheduler_id: str, job: Job, result: JobResult) -> None:
        cur = self.cur
        conn = self.conn
        assert cur is not None and conn is not None
        rid = self._acquired_rowids.pop(result.job_id, None)
        if result.expires_at <= result.finished_at:
            if rid is not None:
                cur.execute("DELETE FROM jobs WHERE rowid = ?", (rid,))
            else:
                cur.execute("DELETE FROM jobs WHERE id = ?", (result.job_id.hex,))
            event = JobReleased.from_result(
                result, scheduler_id, job.task_id, job.schedule_id, job.scheduled_fire_time
            )
        else:
            cur.execute("BEGIN IMMEDIATE")
            try:
                event = self._release_job_in_tx(
                    cur,
                    result,
                    scheduler_id,
                    job.task_id,
                    job.schedule_id,
                    job.scheduled_fire_time,
                )
                cur.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

        if job.acquired_by:
            slot = self._task_slots.get(job.task_id)
            if slot is not None:
                slot[1] -= 1
            self._acquired_count -= 1
            if self._acquired_count <= 0:
                self._acquired_count = 0
                self._min_lease_until = None
        elif job.start_deadline is not None:
            if self._deadline_count > 0:
                self._deadline_count -= 1

        eb = self.store._event_broker
        if type(eb) is LocalEventBroker:
            eb._publish_local_sync(event)
        else:
            await eb.publish(event)

    async def get_job_result(self, job_id: UUID) -> JobResult | None:
        cur = self.cur
        assert cur is not None
        row = cur.execute(
            "DELETE FROM job_results WHERE job_id = ? "
            "RETURNING outcome, started_at, finished_at, expires_at, exception, return_value",
            (job_id.hex,),
        ).fetchone()
        if row is None:
            return None

        serializer = self.store.serializer
        exc = serializer.deserialize(row[4]) if row[4] else None
        ret = serializer.deserialize(row[5]) if row[5] and not row[4] else None
        return JobResult(
            job_id=job_id,
            outcome=JobOutcome[row[0]],
            started_at=_iso_to_dt(row[1]),
            finished_at=datetime.fromisoformat(row[2]),
            expires_at=datetime.fromisoformat(row[3]),
            exception=exc,
            return_value=ret,
        )

    async def extend_acquired_schedule_leases(
        self, scheduler_id: str, schedule_ids: set[str], duration: timedelta
    ) -> None:
        if not schedule_ids:
            return
        cur = self.cur
        assert cur is not None
        acq_iso = (datetime.now(UTC) + duration).isoformat()
        id_list = list(schedule_ids)
        placeholders = ",".join("?" * len(id_list))
        cur.execute(
            f"UPDATE schedules SET acquired_until = ? "
            f"WHERE acquired_by = ? AND id IN ({placeholders})",
            [acq_iso, scheduler_id, *id_list],
        )

    async def extend_acquired_job_leases(
        self, scheduler_id: str, job_ids: set[UUID], duration: timedelta
    ) -> None:
        if not job_ids:
            return
        cur = self.cur
        assert cur is not None
        acq_iso = (datetime.now(UTC) + duration).isoformat()
        hex_ids = [jid.hex for jid in job_ids]
        placeholders = ",".join("?" * len(hex_ids))
        cur.execute(
            f"UPDATE jobs SET acquired_until = ? "
            f"WHERE acquired_by = ? AND id IN ({placeholders})",
            [acq_iso, scheduler_id, *hex_ids],
        )
        self._sync_state()

    async def reap_abandoned_jobs(self, scheduler_id: str) -> None:
        if self._acquired_count == 0:
            return
        cur = self.cur
        conn = self.conn
        assert cur is not None and conn is not None
        events: list[JobReleased] = []
        cur.execute("BEGIN IMMEDIATE")
        try:
            rows = cur.execute(
                "SELECT id, task_id, schedule_id, scheduled_fire_time, result_expiration_time "
                "FROM jobs WHERE acquired_by = ?",
                (scheduler_id,),
            ).fetchall()
            if rows:
                now = datetime.now(UTC)
                for jhex, tid, sid, sft_iso, ret_us in rows:
                    jid = _fast_uuid_hex(jhex)
                    res = JobResult(
                        job_id=jid,
                        outcome=JobOutcome.abandoned,
                        finished_at=now,
                        expires_at=now + (_us_to_td(ret_us) or _ZERO_TD),
                    )
                    events.append(
                        self._release_job_in_tx(
                            cur, res, scheduler_id, tid, sid, _iso_to_dt(sft_iso)
                        )
                    )
            cur.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise

        self._sync_state()
        for ev in events:
            await self._publish(ev)

    async def cleanup(self) -> None:
        cur = self.cur
        conn = self.conn
        assert cur is not None and conn is not None
        events: list[Event] = []
        now = datetime.now(UTC)
        now_iso = now.isoformat()
        cur.execute("BEGIN IMMEDIATE")
        try:
            jr_rows = cur.execute(
                "SELECT job_id, expires_at FROM job_results"
            ).fetchall()
            exp_jr = [
                jhex for jhex, exp_iso in jr_rows if datetime.fromisoformat(exp_iso) <= now
            ]
            if exp_jr:
                placeholders = ",".join("?" * len(exp_jr))
                cur.execute(
                    f"DELETE FROM job_results WHERE job_id IN ({placeholders})", exp_jr
                )

            exp_jobs = cur.execute(
                "SELECT id, task_id, schedule_id, scheduled_fire_time, acquired_by, "
                "result_expiration_time FROM jobs "
                "WHERE acquired_by IS NOT NULL AND acquired_until < ?",
                (now_iso,),
            ).fetchall()
            for jhex, tid, sid, sft_iso, acq_by, ret_us in exp_jobs:
                res = JobResult(
                    job_id=_fast_uuid_hex(jhex),
                    outcome=JobOutcome.abandoned,
                    finished_at=now,
                    expires_at=now + (_us_to_td(ret_us) or _ZERO_TD),
                )
                events.append(
                    self._release_job_in_tx(
                        cur, res, acq_by, tid, sid, _iso_to_dt(sft_iso)
                    )
                )

            exp_scheds = cur.execute(
                "SELECT id, task_id, next_fire_time, next_fire_time_utcoffset "
                "FROM schedules WHERE acquired_by IS NOT NULL AND acquired_until < ?",
                (now_iso,),
            ).fetchall()
            if exp_scheds:
                sids = [r[0] for r in exp_scheds]
                placeholders = ",".join("?" * len(sids))
                cur.execute(
                    f"UPDATE schedules SET acquired_by = NULL, acquired_until = NULL "
                    f"WHERE id IN ({placeholders})",
                    sids,
                )
                for sid, tid, nft, nft_off in exp_scheds:
                    events.append(
                        _make_schedule_updated(sid, tid, _ft_in(nft, nft_off))
                    )

            fin_scheds = cur.execute(
                "SELECT s.id, s.task_id FROM schedules s "
                "LEFT OUTER JOIN jobs j ON j.schedule_id = s.id "
                "WHERE s.next_fire_time IS NULL AND j.id IS NULL"
            ).fetchall()
            if fin_scheds:
                fin_map = dict(fin_scheds)
                placeholders = ",".join("?" * len(fin_map))
                cur.execute(
                    f"DELETE FROM schedules WHERE id IN ({placeholders})",
                    list(fin_map),
                )
                for sid, tid in fin_map.items():
                    events.append(
                        ScheduleRemoved(schedule_id=sid, task_id=tid, finished=True)
                    )

            cur.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise

        self._sync_state()
        for ev in events:
            await self._publish(ev)
