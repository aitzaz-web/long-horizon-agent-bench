from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import AsyncGenerator, Iterable, Mapping, Sequence
from contextlib import (
    AbstractContextManager,
    AsyncExitStack,
    asynccontextmanager,
    nullcontext,
)
from datetime import UTC, datetime, timedelta, timezone
from functools import partial
from logging import Logger
from typing import Any, cast
from uuid import UUID

import anyio
import attrs
import tenacity
from anyio import CancelScope, to_thread
from attr.validators import instance_of
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Enum,
    Integer,
    Interval,
    LargeBinary,
    MetaData,
    SmallInteger,
    Table,
    TypeDecorator,
    Unicode,
    Uuid,
    and_,
    bindparam,
    create_engine,
    false,
    or_,
    select,
)
from sqlalchemy import event as sa_event
from sqlalchemy.engine import URL, Dialect, Result, make_url
from sqlalchemy.exc import (
    CompileError,
    IntegrityError,
    InterfaceError,
    InvalidRequestError,
    ProgrammingError,
)
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine
from sqlalchemy.future import Connection, Engine
from sqlalchemy.schema import CreateSchema
from sqlalchemy.sql import Executable
from sqlalchemy.sql.ddl import DropTable
from sqlalchemy.sql.elements import BindParameter, literal
from sqlalchemy.sql.type_api import TypeEngine

from .._enums import CoalescePolicy, ConflictPolicy, JobOutcome
from .._events import (
    DataStoreEvent,
    Event,
    JobAcquired,
    JobAdded,
    JobDeserializationFailed,
    JobReleased,
    ScheduleAdded,
    ScheduleDeserializationFailed,
    ScheduleRemoved,
    ScheduleUpdated,
    TaskAdded,
    TaskRemoved,
    TaskUpdated,
)
from .._exceptions import (
    ConflictingIdError,
    DeserializationError,
    SerializationError,
    TaskLookupError,
)
from .._structures import Job, JobResult, Schedule, ScheduleResult, Task
from .._utils import create_repr, current_async_library
from ..abc import EventBroker
from .base import BaseExternalDataStore


class EmulatedTimestampTZ(TypeDecorator[datetime]):
    impl = Unicode(32)
    cache_ok = True

    def process_bind_param(
        self, value: datetime | None, dialect: Dialect
    ) -> str | None:
        return value.isoformat() if value is not None else None

    def process_result_value(
        self, value: str | None, dialect: Dialect
    ) -> datetime | None:
        return datetime.fromisoformat(value) if value is not None else None


class EmulatedInterval(TypeDecorator[timedelta]):
    impl = BigInteger()
    cache_ok = True

    def process_bind_param(
        self, value: timedelta | None, dialect: Dialect
    ) -> float | None:
        return value.total_seconds() * 1000000 if value is not None else None

    def process_result_value(
        self, value: int | None, dialect: Dialect
    ) -> timedelta | None:
        return timedelta(seconds=value / 1000000) if value is not None else None


def marshal_timestamp(timestamp: datetime | None, key: str) -> Mapping[str, Any]:
    if timestamp is None:
        return {key: None, key + "_utcoffset": None}

    return {
        key: int(timestamp.timestamp() * 1000_000),
        key + "_utcoffset": cast(timedelta, timestamp.utcoffset()).total_seconds()
        // 60,
    }


class _SingleAttempt:
    """Stands in for :class:`tenacity.AsyncRetrying` when no retrying is needed."""

    __slots__ = ("_used",)

    def __init__(self) -> None:
        self._used = False

    def __aiter__(self) -> _SingleAttempt:
        return self

    async def __anext__(self) -> AbstractContextManager[None]:
        if self._used:
            raise StopAsyncIteration

        self._used = True
        return nullcontext()


def _configure_sqlite_connection(dbapi_connection: Any, connection_record: Any) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
    finally:
        cursor.close()


@attrs.define(eq=False, frozen=True)
class _JobDiscard:
    job_id: UUID
    outcome: JobOutcome
    task_id: str
    schedule_id: str | None
    scheduled_fire_time: datetime | None
    result_expires_at: datetime
    exception: Exception | None = None


@attrs.define(eq=False, repr=False)
class SQLAlchemyDataStore(BaseExternalDataStore):
    """
    Uses a relational database to store data.

    When started, this data store creates the appropriate tables on the given database
    if they're not already present.

    Operations are retried (in accordance to ``retry_settings``) when an operation
    raises either :exc:`OSError` or :exc:`sqlalchemy.exc.InterfaceError`.

    This store has been tested to work with:

     * PostgreSQL (asyncpg and psycopg drivers)
     * MySQL (asyncmy driver)
     * aiosqlite (not recommended right now, as issues like
       `#1032 <https://github.com/agronholm/apscheduler/issues/1032>`_ exist)

    :param engine_or_url: a SQLAlchemy URL or engine (preferably asynchronous, but can
        be synchronous)
    :param schema: a database schema name to use, if not the default

    .. note:: The data store will not manage the life cycle of any engine instance
        passed to it, so you need to close the engine afterwards when you're done with
        it.

    .. warning:: Do not use SQLite when sharing the data store with multiple schedulers,
        as there is an unresolved issue with that
        (`#959 <https://github.com/agronholm/apscheduler/issues/959>`_).
    """

    engine_or_url: str | URL | Engine | AsyncEngine = attrs.field(
        validator=instance_of((str, URL, Engine, AsyncEngine))
    )
    schema: str | None = attrs.field(kw_only=True, default=None)

    _engine: Engine | AsyncEngine = attrs.field(init=False)
    _close_on_exit: bool = attrs.field(init=False, default=False)
    _run_inline: bool = attrs.field(init=False, default=False)
    _raw_sql: bool = attrs.field(init=False, default=False)
    _supports_update_returning: bool = attrs.field(init=False, default=False)
    _supports_tzaware_timestamps: bool = attrs.field(init=False, default=False)
    _supports_native_interval: bool = attrs.field(init=False, default=False)
    _metadata: MetaData = attrs.field(init=False)
    _t_metadata: Table = attrs.field(init=False)
    _t_tasks: Table = attrs.field(init=False)
    _t_schedules: Table = attrs.field(init=False)
    _t_jobs: Table = attrs.field(init=False)
    _t_job_results: Table = attrs.field(init=False)
    _stmt_insert_job: Any = attrs.field(init=False)
    _stmt_insert_job_result: Any = attrs.field(init=False)
    _stmt_delete_job: Any = attrs.field(init=False)
    _stmt_decrement_running_jobs: Any = attrs.field(init=False)
    _stmt_task_slots: Any = attrs.field(init=False)
    _stmt_acquire_jobs: Any = attrs.field(init=False)
    _stmt_mark_jobs_acquired: Any = attrs.field(init=False)
    _stmt_increment_running_jobs: Any = attrs.field(init=False)
    _stmt_insert_schedule: Any = attrs.field(init=False)
    _stmt_release_schedules: Any = attrs.field(init=False)
    _stmt_next_run_time: Any = attrs.field(init=False)
    _stmt_acquire_schedules_returning: Any = attrs.field(init=False)
    _stmt_acquire_schedules: Any = attrs.field(init=False)

    def __attrs_post_init__(self) -> None:
        if isinstance(self.engine_or_url, (str, URL)):
            engine_kwargs: dict[str, Any] = {}
            url = make_url(self.engine_or_url)
            if url.get_backend_name() == "sqlite":
                # Every operation commits its transaction, so there is never anything
                # to roll back when a connection is returned to the pool
                engine_kwargs["pool_reset_on_return"] = None
                if (
                    url.get_driver_name() == "aiosqlite"
                    and url.database
                    and url.database != ":memory:"
                    and "mode=memory" not in url.database
                ):
                    # Operations on a local database file take microseconds, which is
                    # far less than it takes to hand each of them over to the worker
                    # thread of the asynchronous driver, so use the blocking driver
                    # and run the operations directly on the event loop thread
                    url = url.set(drivername="sqlite")
                    self._run_inline = True

            if self._run_inline:
                self._engine = create_engine(url, **engine_kwargs)
            else:
                try:
                    self._engine = create_async_engine(
                        self.engine_or_url, **engine_kwargs
                    )
                except InvalidRequestError:
                    self._engine = create_engine(self.engine_or_url, **engine_kwargs)

            self._close_on_exit = True
            if self._engine.dialect.name == "sqlite":
                database = self._engine.url.database
                if (
                    database
                    and database != ":memory:"
                    and "mode=memory" not in database
                ):
                    # Write-ahead logging with relaxed syncing is much faster and
                    # still safe from database corruption
                    sa_event.listen(
                        self._engine.sync_engine
                        if isinstance(self._engine, AsyncEngine)
                        else self._engine,
                        "connect",
                        _configure_sqlite_connection,
                    )
        else:
            self._engine = self.engine_or_url

        # Generate the table definitions
        prefix = f"{self.schema}." if self.schema else ""
        self._supports_tzaware_timestamps = self._engine.dialect.name in (
            "postgresql",
            "oracle",
        )
        self._supports_native_interval = self._engine.dialect.name == "postgresql"
        self._metadata = self.get_table_definitions()
        self._t_metadata = self._metadata.tables[prefix + "metadata"]
        self._t_tasks = self._metadata.tables[prefix + "tasks"]
        self._t_schedules = self._metadata.tables[prefix + "schedules"]
        self._t_jobs = self._metadata.tables[prefix + "jobs"]
        self._t_job_results = self._metadata.tables[prefix + "job_results"]
        # In inline (SQLite) mode, the simplest hot statements are sent to the driver as
        # plain SQL, which is considerably cheaper than going through the SQL
        # expression layer
        self._raw_sql = self._run_inline and self.schema is None
        self._build_statements()

    def _build_statements(self) -> None:
        # Building statements is surprisingly expensive, so the ones that are used
        # all the time are built once and executed with different parameters
        jobs = self._t_jobs
        tasks = self._t_tasks
        job_results = self._t_job_results
        schedules = self._t_schedules
        self._stmt_insert_job = jobs.insert()
        self._stmt_insert_job_result = job_results.insert()
        self._stmt_delete_job = jobs.delete().where(jobs.c.id == bindparam("p_job_id"))
        self._stmt_decrement_running_jobs = (
            tasks.update()
            .values(running_jobs=tasks.c.running_jobs - 1)
            .where(tasks.c.id == bindparam("p_task_id"))
        )
        self._stmt_task_slots = select(
            tasks.c.max_running_jobs, tasks.c.running_jobs
        ).where(
            or_(
                tasks.c.max_running_jobs.is_(None),
                tasks.c.running_jobs < tasks.c.max_running_jobs,
            )
        )
        self._stmt_acquire_jobs = (
            select(jobs, tasks.c.max_running_jobs, tasks.c.running_jobs)
            .join(tasks, tasks.c.id == jobs.c.task_id)
            .where(
                or_(
                    jobs.c.acquired_until.is_(None),
                    jobs.c.acquired_until < bindparam("p_now"),
                ),
                or_(
                    tasks.c.max_running_jobs.is_(None),
                    tasks.c.running_jobs < tasks.c.max_running_jobs,
                ),
            )
            .order_by(jobs.c.created_at)
            .with_for_update(
                skip_locked=True,
                of=[tasks.c.running_jobs, jobs.c.acquired_by, jobs.c.acquired_until],
            )
            .limit(bindparam("p_limit"))
        )
        self._stmt_mark_jobs_acquired = (
            jobs.update()
            .values(
                acquired_by=bindparam("p_acquired_by"),
                acquired_until=bindparam("p_acquired_until"),
            )
            .where(jobs.c.id.in_(bindparam("p_job_ids", expanding=True)))
        )
        self._stmt_increment_running_jobs = (
            tasks.update()
            .values(running_jobs=tasks.c.running_jobs + bindparam("p_increment"))
            .where(tasks.c.id == bindparam("p_id"))
        )
        self._stmt_insert_schedule = schedules.insert()
        extra_values: dict[str, Any] = {}
        if not self._supports_tzaware_timestamps:
            extra_values["last_fire_time_utcoffset"] = bindparam(
                "p_last_fire_time_utcoffset"
            )
            extra_values["next_fire_time_utcoffset"] = bindparam(
                "p_next_fire_time_utcoffset"
            )

        self._stmt_release_schedules = (
            schedules.update()
            .where(
                and_(
                    schedules.c.id == bindparam("p_id"),
                    schedules.c.acquired_by == bindparam("p_scheduler_id"),
                )
            )
            .values(
                trigger=bindparam("p_trigger"),
                last_fire_time=bindparam("p_last_fire_time"),
                next_fire_time=bindparam("p_next_fire_time"),
                acquired_by=None,
                acquired_until=None,
                **extra_values,
            )
        )
        columns = [schedules.c.next_fire_time]
        if not self._supports_tzaware_timestamps:
            columns.append(schedules.c.next_fire_time_utcoffset)

        self._stmt_next_run_time = (
            select(*columns)
            .where(
                schedules.c.next_fire_time.isnot(None),
                schedules.c.paused == false(),
                schedules.c.acquired_by.is_(None),
            )
            .order_by(schedules.c.next_fire_time)
            .limit(1)
        )
        if self._supports_tzaware_timestamps:
            comparison = schedules.c.next_fire_time <= bindparam("p_now")
        else:
            comparison = schedules.c.next_fire_time <= bindparam(
                "p_now", type_=BigInteger()
            )

        schedules_cte = (
            select(schedules.c.id)
            .where(
                and_(
                    schedules.c.next_fire_time.isnot(None),
                    comparison,
                    schedules.c.paused == false(),
                    or_(
                        schedules.c.acquired_by == bindparam("p_scheduler_id"),
                        schedules.c.acquired_until.is_(None),
                        schedules.c.acquired_until < bindparam("p_now_dt"),
                    ),
                )
            )
            .order_by(schedules.c.next_fire_time)
            .limit(bindparam("p_limit"))
            .with_for_update(skip_locked=True)
            .cte()
        )
        update = (
            schedules.update()
            .where(schedules.c.id.in_(select(schedules_cte.c.id)))
            .values(
                acquired_by=bindparam("p_scheduler_id"),
                acquired_until=bindparam("p_acquired_until"),
            )
        )
        self._stmt_acquire_schedules = update
        self._stmt_acquire_schedules_returning = update.returning(*schedules.columns)

    def __repr__(self) -> str:
        return create_repr(self, url=repr(self._engine.url), schema=self.schema)

    def _retry(self) -> tenacity.AsyncRetrying:
        if self._run_inline:
            # A local database file has no temporary failures worth retrying
            return _SingleAttempt()  # type: ignore[return-value]

        def after_attempt(retry_state: tenacity.RetryCallState) -> None:
            self._logger.warning(
                "Temporary data store error (attempt %d): %s",
                retry_state.attempt_number,
                retry_state.outcome.exception(),
            )

        # OSError is raised by asyncpg if it can't connect
        return tenacity.AsyncRetrying(
            stop=self.retry_settings.stop,
            wait=self.retry_settings.wait,
            retry=tenacity.retry_if_exception_type((InterfaceError, OSError)),
            after=after_attempt,
            sleep=anyio.sleep,
            reraise=True,
        )

    @asynccontextmanager
    async def _begin_transaction(
        self,
    ) -> AsyncGenerator[Connection | AsyncConnection, None]:
        # A shielded cancel scope is injected to the exit stack to allow finalization
        # to occur even when the surrounding cancel scope is cancelled
        async with AsyncExitStack() as exit_stack:
            if isinstance(self._engine, AsyncEngine):
                async_cm = self._engine.begin()
                conn = await async_cm.__aenter__()
                exit_stack.enter_context(CancelScope(shield=True))
                exit_stack.push_async_exit(async_cm.__aexit__)
            else:
                cm = self._engine.begin()
                if self._run_inline:
                    conn = cm.__enter__()
                    exit_stack.enter_context(CancelScope(shield=True))
                    exit_stack.push(cm.__exit__)
                else:
                    conn = await to_thread.run_sync(cm.__enter__)
                    exit_stack.enter_context(CancelScope(shield=True))
                    exit_stack.push_async_exit(partial(to_thread.run_sync, cm.__exit__))

            yield conn

    async def _create_metadata(self, conn: Connection | AsyncConnection) -> None:
        if isinstance(conn, AsyncConnection):
            await conn.run_sync(self._metadata.create_all)
        elif self._run_inline:
            self._metadata.create_all(conn)
        else:
            await to_thread.run_sync(self._metadata.create_all, conn)

    async def _execute(
        self,
        conn: Connection | AsyncConnection,
        statement: Executable,
        parameters: Sequence | Mapping | None = None,
    ):
        if isinstance(conn, AsyncConnection):
            return await conn.execute(statement, parameters)
        elif self._run_inline:
            return conn.execute(statement, parameters)
        else:
            return await to_thread.run_sync(conn.execute, statement, parameters)

    @property
    def _temporary_failure_exceptions(self) -> tuple[type[Exception], ...]:
        # SQlite does not use the network, so it doesn't have "temporary" failures
        if self._engine.dialect.name == "sqlite":
            return ()

        return InterfaceError, OSError

    def _convert_incoming_fire_times(self, data: dict[str, Any]) -> dict[str, Any]:
        for field in ("last_fire_time", "next_fire_time"):
            if not self._supports_tzaware_timestamps:
                utcoffset_minutes = data.pop(f"{field}_utcoffset", None)
                if utcoffset_minutes is not None:
                    tz = timezone(timedelta(minutes=utcoffset_minutes))
                    timestamp = data[field] / 1000_000
                    data[field] = datetime.fromtimestamp(timestamp, tz=tz)

        return data

    def _convert_outgoing_fire_times(self, data: dict[str, Any]) -> dict[str, Any]:
        for field in ("last_fire_time", "next_fire_time"):
            if not self._supports_tzaware_timestamps:
                field_value = data[field]
                if field_value is not None:
                    data[field] = int(field_value.timestamp() * 1000_000)
                    data[f"{field}_utcoffset"] = (
                        field_value.utcoffset().total_seconds() // 60
                    )
                else:
                    data[f"{field}_utcoffset"] = None

        return data

    def get_table_definitions(self) -> MetaData:
        if self._supports_tzaware_timestamps:
            timestamp_type: TypeEngine[datetime] = DateTime(timezone=True)
            last_fire_time_tzoffset_columns: tuple[Column, ...] = (
                Column("last_fire_time", timestamp_type),
            )
            next_fire_time_tzoffset_columns: tuple[Column, ...] = (
                Column("next_fire_time", timestamp_type, index=True),
            )
        else:
            timestamp_type = EmulatedTimestampTZ()
            last_fire_time_tzoffset_columns = (
                Column("last_fire_time", BigInteger),
                Column("last_fire_time_utcoffset", SmallInteger),
            )
            next_fire_time_tzoffset_columns = (
                Column("next_fire_time", BigInteger, index=True),
                Column("next_fire_time_utcoffset", SmallInteger),
            )

        if self._supports_native_interval:
            interval_type: TypeDecorator[timedelta] = Interval(second_precision=6)
        else:
            interval_type = EmulatedInterval()

        if self._engine.dialect.name == "postgresql":
            from sqlalchemy.dialects.postgresql import JSONB

            json_type = JSONB
        else:
            json_type = JSON

        metadata = MetaData(schema=self.schema)
        Table("metadata", metadata, Column("schema_version", Integer, nullable=False))
        Table(
            "tasks",
            metadata,
            Column("id", Unicode(500), primary_key=True),
            Column("func", Unicode(500)),
            Column("job_executor", Unicode(500), nullable=False),
            Column("max_running_jobs", Integer),
            Column("misfire_grace_time", interval_type),
            Column("metadata", json_type, nullable=False),
            Column("running_jobs", Integer, nullable=False, server_default=literal(0)),
        )
        Table(
            "schedules",
            metadata,
            Column("id", Unicode(500), primary_key=True),
            Column("task_id", Unicode(500), nullable=False, index=True),
            Column("trigger", LargeBinary),
            Column("args", LargeBinary),
            Column("kwargs", LargeBinary),
            Column("paused", Boolean, nullable=False, server_default=literal(False)),
            Column("coalesce", Enum(CoalescePolicy, metadata=metadata), nullable=False),
            Column("misfire_grace_time", interval_type),
            Column("max_jitter", interval_type),
            Column("job_executor", Unicode(500), nullable=False),
            Column("job_result_expiration_time", interval_type),
            Column("metadata", json_type, nullable=False),
            *last_fire_time_tzoffset_columns,
            *next_fire_time_tzoffset_columns,
            Column("acquired_by", Unicode(500), index=True),
            Column("acquired_until", timestamp_type),
        )
        Table(
            "jobs",
            metadata,
            Column("id", Uuid, primary_key=True),
            Column("task_id", Unicode(500), nullable=False, index=True),
            Column("args", LargeBinary, nullable=False),
            Column("kwargs", LargeBinary, nullable=False),
            Column("schedule_id", Unicode(500), index=True),
            Column("scheduled_fire_time", timestamp_type),
            Column("executor", Unicode(500), nullable=False),
            Column("jitter", interval_type),
            Column("start_deadline", timestamp_type),
            Column("result_expiration_time", interval_type),
            Column("metadata", json_type, nullable=False),
            Column("created_at", timestamp_type, nullable=False, index=True),
            Column("acquired_by", Unicode(500), index=True),
            Column("acquired_until", timestamp_type),
        )
        Table(
            "job_results",
            metadata,
            Column("job_id", Uuid, primary_key=True),
            Column("outcome", Enum(JobOutcome, metadata=metadata), nullable=False),
            Column("started_at", timestamp_type, index=True),
            Column("finished_at", timestamp_type, nullable=False),
            Column("expires_at", timestamp_type, nullable=False, index=True),
            Column("exception", LargeBinary),
            Column("return_value", LargeBinary),
        )
        return metadata

    async def start(
        self, exit_stack: AsyncExitStack, event_broker: EventBroker, logger: Logger
    ) -> None:
        if (asynclib := current_async_library()) != "asyncio":
            raise RuntimeError(
                f"This data store requires asyncio; currently running: {asynclib}"
            )

        if self._close_on_exit:
            if isinstance(self._engine, AsyncEngine):
                exit_stack.push_async_callback(self._engine.dispose)
            else:
                exit_stack.callback(self._engine.dispose)

        await super().start(exit_stack, event_broker, logger)

        # Verify that the schema is in place
        async for attempt in self._retry():
            with attempt:
                async with self._begin_transaction() as conn:
                    # Create the schema first if it doesn't exist yet
                    if self.schema:
                        await self._execute(
                            conn, CreateSchema(name=self.schema, if_not_exists=True)
                        )

                    if self.start_from_scratch:
                        for table in self._metadata.sorted_tables:
                            await self._execute(conn, DropTable(table, if_exists=True))

                    await self._create_metadata(conn)
                    query = select(self._t_metadata.c.schema_version)
                    result = await self._execute(conn, query)
                    version = result.scalar()
                    if version is None:
                        await self._execute(
                            conn, self._t_metadata.insert(), {"schema_version": 1}
                        )
                    elif version > 1:
                        raise RuntimeError(
                            f"Unexpected schema version ({version}); "
                            f"only version 1 is supported by this version of "
                            f"APScheduler"
                        )

        # Find out if the dialect supports UPDATE...RETURNING
        async for attempt in self._retry():
            with attempt:
                update = (
                    self._t_metadata.update()
                    .values(schema_version=self._t_metadata.c.schema_version)
                    .returning(self._t_metadata.c.schema_version)
                )
                async with self._begin_transaction() as conn:
                    try:
                        await self._execute(conn, update)
                    except (CompileError, ProgrammingError):
                        pass  # the support flag is False by default
                    else:
                        self._supports_update_returning = True

    async def _deserialize_schedules(self, result: Result) -> list[Schedule]:
        schedules: list[Schedule] = []
        for row in result:
            try:
                schedules.append(
                    Schedule.unmarshal(
                        self.serializer,
                        self._convert_incoming_fire_times(row._asdict()),
                    )
                )
            except SerializationError as exc:
                await self._event_broker.publish(
                    ScheduleDeserializationFailed(schedule_id=row.id, exception=exc)
                )

        return schedules

    async def _deserialize_jobs(self, result: Result) -> list[Job]:
        jobs: list[Job] = []
        for row in result:
            try:
                jobs.append(Job.unmarshal(self.serializer, row._asdict()))
            except SerializationError as exc:
                await self._event_broker.publish(
                    JobDeserializationFailed(job_id=row.id, exception=exc)
                )

        return jobs

    async def add_task(self, task: Task) -> None:
        insert = self._t_tasks.insert().values(
            id=task.id,
            func=task.func,
            job_executor=task.job_executor,
            max_running_jobs=task.max_running_jobs,
            misfire_grace_time=task.misfire_grace_time,
            metadata=task.metadata,
        )
        try:
            async for attempt in self._retry():
                with attempt:
                    async with self._begin_transaction() as conn:
                        await self._execute(conn, insert)
        except IntegrityError:
            update = (
                self._t_tasks.update()
                .values(
                    func=task.func,
                    job_executor=task.job_executor,
                    max_running_jobs=task.max_running_jobs,
                    misfire_grace_time=task.misfire_grace_time,
                    metadata=task.metadata,
                )
                .where(self._t_tasks.c.id == task.id)
            )
            async for attempt in self._retry():
                with attempt:
                    async with self._begin_transaction() as conn:
                        await self._execute(conn, update)

            await self._event_broker.publish(TaskUpdated(task_id=task.id))
        else:
            await self._event_broker.publish(TaskAdded(task_id=task.id))

    async def remove_task(self, task_id: str) -> None:
        delete = self._t_tasks.delete().where(self._t_tasks.c.id == task_id)
        async for attempt in self._retry():
            with attempt:
                async with self._begin_transaction() as conn:
                    result = await self._execute(conn, delete)
                    if result.rowcount == 0:
                        raise TaskLookupError(task_id)
                    else:
                        await self._event_broker.publish(TaskRemoved(task_id=task_id))

    async def get_task(self, task_id: str) -> Task:
        query = self._t_tasks.select().where(self._t_tasks.c.id == task_id)
        async for attempt in self._retry():
            with attempt:
                async with self._begin_transaction() as conn:
                    result = await self._execute(conn, query)
                    row = result.first()

        if row:
            return Task.unmarshal(self.serializer, row._asdict())
        else:
            raise TaskLookupError(task_id)

    async def get_tasks(self) -> list[Task]:
        query = self._t_tasks.select().order_by(self._t_tasks.c.id)
        async for attempt in self._retry():
            with attempt:
                async with self._begin_transaction() as conn:
                    result = await self._execute(conn, query)
                    tasks = [
                        Task.unmarshal(self.serializer, row._asdict()) for row in result
                    ]

        return tasks

    async def add_schedule(
        self, schedule: Schedule, conflict_policy: ConflictPolicy
    ) -> None:
        event: DataStoreEvent
        values = self._convert_outgoing_fire_times(schedule.marshal(self.serializer))
        try:
            async for attempt in self._retry():
                with attempt:
                    async with self._begin_transaction() as conn:
                        await self._execute(conn, self._stmt_insert_schedule, values)
        except IntegrityError:
            if conflict_policy is ConflictPolicy.exception:
                raise ConflictingIdError(schedule.id) from None
            elif conflict_policy is ConflictPolicy.replace:
                del values["id"]
                update = (
                    self._t_schedules.update()
                    .where(self._t_schedules.c.id == schedule.id)
                    .values(**values)
                )
                async for attempt in self._retry():
                    with attempt:
                        async with self._begin_transaction() as conn:
                            await self._execute(conn, update)

                event = ScheduleUpdated(
                    schedule_id=schedule.id,
                    task_id=schedule.task_id,
                    next_fire_time=schedule.next_fire_time,
                )
                await self._event_broker.publish(event)
        else:
            event = ScheduleAdded(
                schedule_id=schedule.id,
                task_id=schedule.task_id,
                next_fire_time=schedule.next_fire_time,
            )
            await self._event_broker.publish(event)

    async def remove_schedules(self, ids: Iterable[str]) -> None:
        async for attempt in self._retry():
            with attempt:
                async with self._begin_transaction() as conn:
                    if self._supports_update_returning:
                        delete_returning = (
                            self._t_schedules.delete()
                            .where(self._t_schedules.c.id.in_(ids))
                            .returning(
                                self._t_schedules.c.id, self._t_schedules.c.task_id
                            )
                        )
                        removed_ids: list[tuple[str, str]] = [
                            (row[0], row[1])
                            for row in await self._execute(conn, delete_returning)
                        ]
                    else:
                        query = select(
                            self._t_schedules.c.id, self._t_schedules.c.task_id
                        ).where(self._t_schedules.c.id.in_(ids))
                        ids_to_remove: list[str] = []
                        removed_ids = []
                        for schedule_id, task_id in await self._execute(conn, query):
                            ids_to_remove.append(schedule_id)
                            removed_ids.append((schedule_id, task_id))

                        delete = self._t_schedules.delete().where(
                            self._t_schedules.c.id.in_(ids_to_remove)
                        )
                        await self._execute(conn, delete)

        for schedule_id, task_id in removed_ids:
            await self._event_broker.publish(
                ScheduleRemoved(
                    schedule_id=schedule_id, task_id=task_id, finished=False
                )
            )

    async def get_schedules(self, ids: set[str] | None = None) -> list[Schedule]:
        query = self._t_schedules.select().order_by(self._t_schedules.c.id)
        if ids:
            query = query.where(self._t_schedules.c.id.in_(ids))

        async for attempt in self._retry():
            with attempt:
                async with self._begin_transaction() as conn:
                    result = await self._execute(conn, query)

        return await self._deserialize_schedules(result)

    async def acquire_schedules(
        self, scheduler_id: str, lease_duration: timedelta, limit: int
    ) -> list[Schedule]:
        async for attempt in self._retry():
            with attempt:
                async with self._begin_transaction() as conn:
                    now = datetime.now(UTC)
                    acquired_until = now + lease_duration
                    params = {
                        "p_scheduler_id": scheduler_id,
                        "p_now": now
                        if self._supports_tzaware_timestamps
                        else int(now.timestamp() * 1000_000),
                        "p_now_dt": now,
                        "p_limit": limit,
                        "p_acquired_until": acquired_until,
                    }
                    if self._supports_update_returning:
                        result = await self._execute(
                            conn, self._stmt_acquire_schedules_returning, params
                        )
                    else:
                        await self._execute(conn, self._stmt_acquire_schedules, params)
                        query = self._t_schedules.select().where(
                            and_(self._t_schedules.c.acquired_by == scheduler_id)
                        )
                        result = await self._execute(conn, query)

                    schedules = await self._deserialize_schedules(result)

        return schedules

    async def release_schedules(
        self, scheduler_id: str, results: Sequence[ScheduleResult]
    ) -> None:
        task_ids = {result.schedule_id: result.task_id for result in results}
        next_fire_times = {
            result.schedule_id: result.next_fire_time for result in results
        }
        async for attempt in self._retry():
            with attempt:
                async with self._begin_transaction() as conn:
                    update_events: list[ScheduleUpdated] = []
                    finished_schedule_ids: list[str] = []
                    update_args: list[dict[str, Any]] = []
                    for result in results:
                        try:
                            serialized_trigger = self.serializer.serialize(
                                result.trigger
                            )
                        except SerializationError:
                            self._logger.exception(
                                "Error serializing trigger for schedule %r – "
                                "removing from data store",
                                result.schedule_id,
                            )
                            finished_schedule_ids.append(result.schedule_id)
                            continue

                        if self._supports_tzaware_timestamps:
                            update_args.append(
                                {
                                    "p_id": result.schedule_id,
                                    "p_trigger": serialized_trigger,
                                    "p_last_fire_time": result.last_fire_time,
                                    "p_next_fire_time": result.next_fire_time,
                                }
                            )
                        else:
                            update_args.append(
                                {
                                    "p_id": result.schedule_id,
                                    "p_trigger": serialized_trigger,
                                    **marshal_timestamp(
                                        result.last_fire_time, "p_last_fire_time"
                                    ),
                                    **marshal_timestamp(
                                        result.next_fire_time, "p_next_fire_time"
                                    ),
                                }
                            )

                    # Update schedules
                    if update_args:
                        for args in update_args:
                            args["p_scheduler_id"] = scheduler_id

                        # TODO: actually check which rows were updated?
                        await self._execute(
                            conn, self._stmt_release_schedules, update_args
                        )
                        updated_ids = list(next_fire_times)

                        for schedule_id in updated_ids:
                            event = ScheduleUpdated(
                                schedule_id=schedule_id,
                                task_id=task_ids[schedule_id],
                                next_fire_time=next_fire_times[schedule_id],
                            )
                            update_events.append(event)

                    # Remove schedules that failed to serialize
                    if finished_schedule_ids:
                        delete = self._t_schedules.delete().where(
                            self._t_schedules.c.id.in_(finished_schedule_ids)
                        )
                        await self._execute(conn, delete)

        for event in update_events:
            await self._event_broker.publish(event)

        for schedule_id in finished_schedule_ids:
            await self._event_broker.publish(
                ScheduleRemoved(
                    schedule_id=schedule_id,
                    task_id=task_ids[schedule_id],
                    finished=True,
                )
            )

    async def get_next_schedule_run_time(self) -> datetime | None:
        statenent = self._stmt_next_run_time
        async for attempt in self._retry():
            with attempt:
                async with self._begin_transaction() as conn:
                    result = await self._execute(conn, statenent)

        if not self._supports_tzaware_timestamps:
            if row := result.first():
                tz = timezone(timedelta(minutes=row[1]))
                return datetime.fromtimestamp(row[0] / 1000_000, tz=tz)
            else:
                return None

        return result.scalar()

    def _insert_jobs_raw(
        self, conn: Connection, marshalled: list[dict[str, Any]]
    ) -> None:
        # Equivalent to executing self._stmt_insert_job with the same parameters, for
        # new jobs (that is, ones that are not marked as acquired)
        conn.exec_driver_sql(
            "INSERT INTO jobs (id, task_id, args, kwargs, schedule_id, "
            "scheduled_fire_time, executor, jitter, start_deadline, "
            "result_expiration_time, metadata, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    m["id"].hex,
                    m["task_id"],
                    m["args"],
                    m["kwargs"],
                    m["schedule_id"],
                    m["scheduled_fire_time"].isoformat()
                    if m["scheduled_fire_time"] is not None
                    else None,
                    m["executor"],
                    m["jitter"].total_seconds() * 1000000,
                    m["start_deadline"].isoformat()
                    if m["start_deadline"] is not None
                    else None,
                    m["result_expiration_time"].total_seconds() * 1000000,
                    json.dumps(m["metadata"]),
                    m["created_at"].isoformat(),
                )
                for m in marshalled
            ],
        )

    async def add_job(self, job: Job) -> None:
        marshalled = job.marshal(self.serializer)
        async for attempt in self._retry():
            with attempt:
                async with self._begin_transaction() as conn:
                    if self._raw_sql and "acquired_by" not in marshalled:
                        self._insert_jobs_raw(conn, [marshalled])
                    else:
                        await self._execute(conn, self._stmt_insert_job, marshalled)

        event = JobAdded(
            job_id=job.id,
            task_id=job.task_id,
            schedule_id=job.schedule_id,
        )
        await self._event_broker.publish(event)

    async def _add_jobs(self, jobs: Sequence[Job]) -> None:
        # Adds several jobs in a single transaction (not part of the public API)
        marshalled = [job.marshal(self.serializer) for job in jobs]
        async for attempt in self._retry():
            with attempt:
                async with self._begin_transaction() as conn:
                    if self._raw_sql and all(
                        "acquired_by" not in item for item in marshalled
                    ):
                        self._insert_jobs_raw(conn, marshalled)
                    else:
                        await self._execute(conn, self._stmt_insert_job, marshalled)

        for job in jobs:
            await self._event_broker.publish(
                JobAdded(
                    job_id=job.id,
                    task_id=job.task_id,
                    schedule_id=job.schedule_id,
                )
            )

    async def get_jobs(self, ids: Iterable[UUID] | None = None) -> list[Job]:
        query = self._t_jobs.select().order_by(self._t_jobs.c.id)
        if ids:
            job_ids = list(ids)
            query = query.where(self._t_jobs.c.id.in_(job_ids))

        async for attempt in self._retry():
            with attempt:
                async with self._begin_transaction() as conn:
                    result = await self._execute(conn, query)

        return await self._deserialize_jobs(result)

    async def acquire_jobs(
        self, scheduler_id: str, lease_duration: timedelta, limit: int | None = None
    ) -> list[Job]:
        events: list[JobAcquired | JobReleased] = []
        async for attempt in self._retry():
            with attempt:
                async with self._begin_transaction() as conn:
                    now = datetime.now(UTC)
                    acquired_until = now + lease_duration

                    # Find out how many jobs the tasks have room for. If there is no
                    # room at all, there is no need to look at the jobs.
                    if self._raw_sql:
                        slots = conn.exec_driver_sql(
                            "SELECT max_running_jobs, running_jobs FROM tasks "
                            "WHERE max_running_jobs IS NULL "
                            "OR running_jobs < max_running_jobs"
                        )
                    else:
                        slots = await self._execute(conn, self._stmt_task_slots)

                    total_slots: float = 0
                    for max_running_jobs, running_jobs in slots:
                        if max_running_jobs is None:
                            total_slots = float("inf")
                            break

                        total_slots += max_running_jobs - running_jobs

                    if not total_slots:
                        return []

                    if limit is None or total_slots < limit:
                        limit = (
                            None if total_slots == float("inf") else int(total_slots)
                        )

                    result = await self._execute(
                        conn,
                        self._stmt_acquire_jobs,
                        {
                            "p_now": now,
                            "p_limit": limit if limit is not None else 2**31 - 1,
                        },
                    )
                    acquired_jobs: list[Job] = []
                    discarded_jobs: list[_JobDiscard] = []
                    task_job_slots_left: dict[str, float] = defaultdict(
                        lambda: float("inf")
                    )
                    running_job_count_increments: dict[str, int] = defaultdict(
                        lambda: 0
                    )
                    for row in result:
                        job_dict = row._asdict()
                        task_max_running_jobs = job_dict.pop("max_running_jobs")
                        task_running_jobs = job_dict.pop("running_jobs")
                        if task_max_running_jobs is not None:
                            task_job_slots_left.setdefault(
                                row.task_id, task_max_running_jobs - task_running_jobs
                            )
                            if not task_job_slots_left[row.task_id]:
                                continue

                        # Deserialize the job
                        try:
                            job = Job.unmarshal(self.serializer, job_dict)
                        except DeserializationError as exc:
                            # Deserialization failed, so record the exception as the job
                            # result
                            discarded_jobs.append(
                                _JobDiscard(
                                    job_id=row.id,
                                    outcome=JobOutcome.deserialization_failed,
                                    task_id=row.task_id,
                                    schedule_id=row.schedule_id,
                                    scheduled_fire_time=row.scheduled_fire_time,
                                    result_expires_at=now + row.result_expiration_time,
                                    exception=exc,
                                )
                            )
                            continue

                        # Discard the job if its start deadline has passed
                        if job.start_deadline and job.start_deadline < now:
                            discarded_jobs.append(
                                _JobDiscard(
                                    job_id=row.id,
                                    outcome=JobOutcome.missed_start_deadline,
                                    task_id=row.task_id,
                                    schedule_id=row.schedule_id,
                                    scheduled_fire_time=row.scheduled_fire_time,
                                    result_expires_at=now + row.result_expiration_time,
                                )
                            )
                            continue

                        # Skip the job if no more slots are available
                        if not task_job_slots_left[job.task_id]:
                            self._logger.debug(
                                "Skipping job %s because task %r has the maximum "
                                "number of %d jobs already running",
                                job.id,
                                job.task_id,
                                task_max_running_jobs,
                            )
                            continue

                        task_job_slots_left[job.task_id] -= 1
                        running_job_count_increments[job.task_id] += 1
                        job.acquired_by = scheduler_id
                        job.acquired_until = acquired_until
                        acquired_jobs.append(job)
                        events.append(
                            JobAcquired.from_job(job, scheduler_id=scheduler_id)
                        )

                    if acquired_jobs:
                        # Mark the acquired jobs as acquired by this worker
                        acquired_job_ids = [job.id for job in acquired_jobs]
                        if self._raw_sql and len(acquired_job_ids) <= 500:
                            conn.exec_driver_sql(
                                "UPDATE jobs SET acquired_by=?, acquired_until=? "
                                "WHERE id IN (%s)"
                                % ",".join("?" * len(acquired_job_ids)),
                                (
                                    scheduler_id,
                                    acquired_until.isoformat(),
                                    *[job_id.hex for job_id in acquired_job_ids],
                                ),
                            )
                            conn.exec_driver_sql(
                                "UPDATE tasks SET running_jobs=running_jobs + ? "
                                "WHERE id = ?",
                                [
                                    (increment, task_id)
                                    for task_id, increment in (
                                        running_job_count_increments.items()
                                    )
                                ],
                            )
                        else:
                            await self._execute(
                                conn,
                                self._stmt_mark_jobs_acquired,
                                {
                                    "p_acquired_by": scheduler_id,
                                    "p_acquired_until": acquired_until,
                                    "p_job_ids": acquired_job_ids,
                                },
                            )

                            # Increment the running job counters on each task
                            params = [
                                {"p_id": task_id, "p_increment": increment}
                                for task_id, increment in (
                                    running_job_count_increments.items()
                                )
                            ]
                            await self._execute(
                                conn, self._stmt_increment_running_jobs, params
                            )

                    # Discard the jobs that could not start
                    for discard in discarded_jobs:
                        result = JobResult(
                            job_id=discard.job_id,
                            outcome=discard.outcome,
                            finished_at=now,
                            expires_at=discard.result_expires_at,
                            exception=discard.exception,
                        )
                        events.append(
                            await self._release_job(
                                conn,
                                result,
                                scheduler_id,
                                discard.task_id,
                                discard.schedule_id,
                                discard.scheduled_fire_time,
                                decrement_running_job_count=False,
                            )
                        )

        # Publish the appropriate events
        for event in events:
            await self._event_broker.publish(event)

        return acquired_jobs

    async def _release_job(
        self,
        conn: Connection | AsyncConnection,
        result: JobResult,
        scheduler_id: str,
        task_id: str,
        schedule_id: str | None = None,
        scheduled_fire_time: datetime | None = None,
        *,
        decrement_running_job_count: bool = True,
    ) -> JobReleased:
        # Record the job result
        if result.expires_at > result.finished_at:
            marshalled = result.marshal(self.serializer)
            await self._execute(conn, self._stmt_insert_job_result, marshalled)

        # Decrement the number of running jobs for this task
        if self._raw_sql:
            if decrement_running_job_count:
                conn.exec_driver_sql(
                    "UPDATE tasks SET running_jobs=running_jobs - 1 WHERE id = ?",
                    (task_id,),
                )

            # Delete the job
            conn.exec_driver_sql(
                "DELETE FROM jobs WHERE id = ?", (result.job_id.hex,)
            )
        else:
            if decrement_running_job_count:
                await self._execute(
                    conn, self._stmt_decrement_running_jobs, {"p_task_id": task_id}
                )

            # Delete the job
            await self._execute(
                conn, self._stmt_delete_job, {"p_job_id": result.job_id}
            )

        # Create the event, to be sent after commit
        return JobReleased.from_result(
            result, scheduler_id, task_id, schedule_id, scheduled_fire_time
        )

    async def release_job(self, scheduler_id: str, job: Job, result: JobResult) -> None:
        async for attempt in self._retry():
            with attempt:
                async with self._begin_transaction() as conn:
                    event = await self._release_job(
                        conn,
                        result,
                        scheduler_id,
                        job.task_id,
                        job.schedule_id,
                        job.scheduled_fire_time,
                    )

        # Notify other schedulers
        await self._event_broker.publish(event)

    async def get_job_result(self, job_id: UUID) -> JobResult | None:
        async for attempt in self._retry():
            with attempt:
                async with self._begin_transaction() as conn:
                    # Retrieve the result
                    query = self._t_job_results.select().where(
                        self._t_job_results.c.job_id == job_id
                    )
                    if row := (await self._execute(conn, query)).one_or_none():
                        # Delete the result
                        delete = self._t_job_results.delete().where(
                            self._t_job_results.c.job_id == job_id
                        )
                        await self._execute(conn, delete)

        return JobResult.unmarshal(self.serializer, row._asdict()) if row else None

    async def extend_acquired_schedule_leases(
        self, scheduler_id: str, schedule_ids: set[str], duration: timedelta
    ) -> None:
        async for attempt in self._retry():
            with attempt:
                async with self._begin_transaction() as conn:
                    new_acquired_until = datetime.now(UTC) + duration
                    update = (
                        self._t_schedules.update()
                        .values(acquired_until=new_acquired_until)
                        .where(
                            self._t_schedules.c.acquired_by == scheduler_id,
                            self._t_schedules.c.id.in_(schedule_ids),
                        )
                    )
                    await self._execute(conn, update)

    async def extend_acquired_job_leases(
        self, scheduler_id: str, job_ids: set[UUID], duration: timedelta
    ) -> None:
        async for attempt in self._retry():
            with attempt:
                async with self._begin_transaction() as conn:
                    new_acquired_until = datetime.now(UTC) + duration
                    update = (
                        self._t_jobs.update()
                        .values(acquired_until=new_acquired_until)
                        .where(
                            self._t_jobs.c.acquired_by == scheduler_id,
                            self._t_jobs.c.id.in_(job_ids),
                        )
                    )
                    await self._execute(conn, update)

    async def reap_abandoned_jobs(self, scheduler_id: str) -> None:
        query = (
            select(self._t_jobs)
            .where(self._t_jobs.c.acquired_by == scheduler_id)
            .with_for_update()
        )
        async for attempt in self._retry():
            events: list[JobReleased] = []
            with attempt:
                async with self._begin_transaction() as conn:
                    if results := await self._execute(conn, query):
                        for row in results:
                            job_dict = self._convert_incoming_fire_times(row._asdict())
                            job = Job.unmarshal(
                                self.serializer, {**job_dict, "args": (), "kwargs": {}}
                            )
                            result = JobResult.from_job(job, JobOutcome.abandoned)
                            event = await self._release_job(
                                conn,
                                result,
                                scheduler_id,
                                job.task_id,
                                job.schedule_id,
                                job.scheduled_fire_time,
                            )
                            events.append(event)

            for event in events:
                await self._event_broker.publish(event)

    async def cleanup(self) -> None:
        async for attempt in self._retry():
            with attempt:
                events: list[Event] = []
                async with self._begin_transaction() as conn:
                    # Purge expired job results
                    delete = self._t_job_results.delete().where(
                        self._t_job_results.c.expires_at <= datetime.now(UTC)
                    )
                    await self._execute(conn, delete)

                    # Finish any jobs whose leases have expired
                    now = datetime.now(UTC)
                    query = select(
                        self._t_jobs.c.id,
                        self._t_jobs.c.task_id,
                        self._t_jobs.c.schedule_id,
                        self._t_jobs.c.scheduled_fire_time,
                        self._t_jobs.c.acquired_by,
                        self._t_jobs.c.result_expiration_time,
                    ).where(
                        self._t_jobs.c.acquired_by.isnot(None),
                        self._t_jobs.c.acquired_until < now,
                    )
                    for row in await self._execute(conn, query):
                        result = JobResult(
                            job_id=row.id,
                            outcome=JobOutcome.abandoned,
                            finished_at=now,
                            expires_at=now + row.result_expiration_time,
                        )
                        events.append(
                            await self._release_job(
                                conn,
                                result,
                                row.acquired_by,
                                row.task_id,
                                row.schedule_id,
                                row.scheduled_fire_time,
                            )
                        )

                    # Release any schedules whose leases have expired
                    columns = [
                        self._t_schedules.c.id,
                        self._t_schedules.c.task_id,
                        self._t_schedules.c.next_fire_time,
                    ]
                    if not self._supports_tzaware_timestamps:
                        columns.append(self._t_schedules.c.next_fire_time_utcoffset)

                    query = select(*columns).where(
                        self._t_schedules.c.acquired_by.isnot(None),
                        self._t_schedules.c.acquired_until < now,
                    )
                    expired_schedule_ids: list[str] = []
                    for row in await self._execute(conn, query):
                        schedule_dict = self._convert_incoming_fire_times(row._asdict())
                        expired_schedule_ids.append(schedule_dict["id"])
                        events.append(
                            ScheduleUpdated(
                                schedule_id=schedule_dict["id"],
                                task_id=schedule_dict["task_id"],
                                next_fire_time=schedule_dict["next_fire_time"],
                            )
                        )

                    if expired_schedule_ids:
                        update = (
                            self._t_schedules.update()
                            .where(self._t_schedules.c.id.in_(expired_schedule_ids))
                            .values(acquired_by=None, acquired_until=None)
                        )
                        await self._execute(conn, update)

                    # Clean up finished schedules that have no running jobs
                    query = (
                        select(self._t_schedules.c.id, self._t_schedules.c.task_id)
                        .outerjoin(
                            self._t_jobs,
                            self._t_jobs.c.schedule_id == self._t_schedules.c.id,
                        )
                        .where(
                            self._t_schedules.c.next_fire_time.is_(None),
                            self._t_jobs.c.id.is_(None),
                        )
                    )
                    results = await self._execute(conn, query)
                    if finished_schedule_ids := dict(results.all()):
                        delete = self._t_schedules.delete().where(
                            self._t_schedules.c.id.in_(finished_schedule_ids)
                        )
                        await self._execute(conn, delete)

                    for schedule_id, task_id in finished_schedule_ids.items():
                        events.append(
                            ScheduleRemoved(
                                schedule_id=schedule_id,
                                task_id=task_id,
                                finished=True,
                            )
                        )

                # Publish any events produced from the operations
                for event in events:
                    await self._event_broker.publish(event)
