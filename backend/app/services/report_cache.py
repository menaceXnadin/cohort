"""School-wide reports at a large university: prepared in the background and kept for a while.

Reports over the whole school count every attendance record of the term. With millions of
records that takes seconds, and building the result would hold up every other request. So once
the attendance table is large (:data:`LARGE_SCHOOL_RECORDS`):

* a report is built in a worker thread with its own event loop and database connection;
* the result is kept. For :data:`FRESH_SECONDS` it is simply returned; after that it is still
  returned at once, marked ``refreshing``, while a new one is built;
* the reports registered with :func:`keep_warm` are rebuilt by the scheduler, so the first
  visitor doesn't wait either.

Smaller schools always get live figures. Results live in memory: a restart forgets them.
"""
from __future__ import annotations

import asyncio
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.clock import app_now
from app.core.config import settings
from app.services.attendance_policy import get_attendance_policy
from app.services.domain_errors import DomainError

logger = logging.getLogger(__name__)

LARGE_SCHOOL_RECORDS = 500_000
FRESH_SECONDS = 15 * 60
USABLE_SECONDS = 24 * 3600  # older than this, wait for the new one
WARM_SECONDS = 6 * 3600     # how old a kept-warm report may get
MAX_REPORTS = 100

Build = Callable[[AsyncSession], Awaitable[dict[str, Any]]]


@dataclass
class _Report:
    result: dict[str, Any]
    as_of: str
    built_at: float  # monotonic


_reports: dict[tuple, _Report] = {}
_building: dict[tuple, asyncio.Task] = {}
_warm: list[tuple[tuple, Build]] = []
_threads = ThreadPoolExecutor(max_workers=2, thread_name_prefix="report")


async def is_large_school(db: AsyncSession) -> bool:
    """By PostgreSQL's own row estimate, which costs nothing to read."""
    rows = (await db.execute(text(
        "SELECT reltuples FROM pg_class WHERE oid = to_regclass('attendance_records')"))).scalar()
    return rows is not None and rows >= LARGE_SCHOOL_RECORDS


async def report(db: AsyncSession, key: tuple, build: Build) -> dict[str, Any]:
    """``build(db)`` plus ``as_of`` (when it was counted) and ``refreshing`` (newer figures are on
    their way). ``key`` names the report and all of its options."""
    if not await is_large_school(db):
        return {**await build(db), "as_of": app_now().isoformat(), "refreshing": False}
    key = (*key, repr(await get_attendance_policy(db)))  # new rules: never show old bands
    kept = _reports.get(key)
    age = time.monotonic() - kept.built_at if kept else None
    if kept is None or age >= FRESH_SECONDS:
        task = _start(key, build)
        if kept is None or age >= USABLE_SECONDS:
            kept = await asyncio.shield(task)  # others may be waiting for it too
            age = 0.0
    return {**kept.result, "as_of": kept.as_of, "refreshing": age >= FRESH_SECONDS}


def keep_warm(key: tuple, build: Build) -> None:
    """Let the scheduler prepare this report. ``key`` as in :func:`report`."""
    _warm.append((key, build))


async def warm(db: AsyncSession) -> None:
    """Rebuild the kept-warm reports that are missing or old, one after the other."""
    if not _warm or not await is_large_school(db):
        return
    policy = repr(await get_attendance_policy(db))
    await db.rollback()  # don't hold a transaction open meanwhile
    for name, build in _warm:
        key = (*name, policy)
        kept = _reports.get(key)
        if kept is None or time.monotonic() - kept.built_at >= WARM_SECONDS:
            await asyncio.wait([_start(key, build)])


def clear() -> None:
    _reports.clear()


def _start(key: tuple, build: Build) -> asyncio.Task:
    """The running build of this report, or a new one."""
    task = _building.get(key)
    if task is None:
        task = _building[key] = asyncio.create_task(_build(key, build))
        task.add_done_callback(lambda done: _finished(key, done))
    return task


async def _build(key: tuple, build: Build) -> _Report:
    as_of, begin = app_now().isoformat(), time.monotonic()
    result = await asyncio.get_running_loop().run_in_executor(_threads, lambda: asyncio.run(_in_thread(build)))
    logger.info("Report %s built in %.1f s", key[:-1], time.monotonic() - begin)
    done = _reports[key] = _Report(result, as_of, time.monotonic())
    while len(_reports) > MAX_REPORTS:
        del _reports[min(_reports, key=lambda k: _reports[k].built_at)]
    return done


def _finished(key: tuple, task: asyncio.Task) -> None:
    _building.pop(key, None)
    error = None if task.cancelled() else task.exception()
    if error is not None and not isinstance(error, DomainError):
        logger.error("Could not build report %s", key[:-1], exc_info=error)


async def _in_thread(build: Build) -> dict[str, Any]:
    # A connection belongs to the event loop that opened it, so the app's pool can't be used here.
    # More memory than usual keeps the grouping of millions of rows off the disk.
    engine = create_async_engine(settings.database_url, poolclass=NullPool, hide_parameters=True,
                                 connect_args={"server_settings": {"work_mem": "64MB"}})
    try:
        async with AsyncSession(engine, expire_on_commit=False) as db:
            return await build(db)
    finally:
        await engine.dispose()
