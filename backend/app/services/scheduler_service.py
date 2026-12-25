"""Background scheduler (DOMAIN_RULES §7, §13.1, §13.11).

Runs the auto-absent job (session materialization + finalization of held sessions) every
10 minutes, with the first run shortly after startup (not after a full interval). There is no
time-of-day window: the job is idempotent and every "now" decision is made by the job itself
through ``app.core.clock`` (APP_TIMEZONE), never the host's naive local time.

The scheduler starts only when BOTH ``settings.run_scheduler`` (env ``RUN_SCHEDULER``: does this
process run background jobs?) and ``settings.enable_auto_absent_scheduler`` (env
``ENABLE_AUTO_ABSENT_SCHEDULER``: is the job enabled at all?) are true. Running it in several
workers is still safe: each run takes a PostgreSQL advisory lock (Rule §13.11).
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Optional

from app.core.clock import app_now
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.services import admissions, auth_sessions, email_outbox, library, report_cache
from app.services.auto_absent_service import auto_absent_service

logger = logging.getLogger(__name__)


class SchedulerService:
    """Single asyncio task looping over the periodic jobs."""

    def __init__(self) -> None:
        self.task: Optional[asyncio.Task] = None
        self.running = False
        self.enabled = bool(settings.run_scheduler and settings.enable_auto_absent_scheduler)
        self.check_interval_minutes = 10
        self.initial_delay_seconds = 30
        self.last_run_at: Optional[datetime] = None
        self.next_run_at: Optional[datetime] = None
        self.started_at: Optional[datetime] = None
        self.last_success_at: Optional[datetime] = None
        self.last_result: Optional[dict] = None

    async def start(self) -> None:
        """Start the loop (no-op when disabled or already running). Never raises."""
        try:
            if not self.enabled:
                logger.info(
                    "Background scheduler disabled (RUN_SCHEDULER=%s, ENABLE_AUTO_ABSENT_SCHEDULER=%s)",
                    settings.run_scheduler, settings.enable_auto_absent_scheduler,
                )
                return
            if self.running:
                logger.warning("Scheduler already running")
                return
            self.running = True
            self.started_at = app_now()
            self.next_run_at = app_now() + timedelta(seconds=self.initial_delay_seconds)
            self.task = asyncio.create_task(self._run_scheduler(), name="attendai-scheduler")
            logger.info("Background scheduler started (every %s min, first run in %ss)",
                        self.check_interval_minutes, self.initial_delay_seconds)
        except Exception:  # pragma: no cover - never block application startup
            self.running = False
            logger.exception("Failed to start background scheduler")

    async def stop(self) -> None:
        """Cancel the loop and wait for it. Never raises."""
        if not self.running and self.task is None:
            return
        self.running = False
        task, self.task = self.task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        self.next_run_at = None
        logger.info("Background scheduler stopped")

    def health(self) -> str:
        """``off``, ``ok`` or ``failing`` (three runs in a row didn't finish)."""
        if not self.enabled:
            return "off"
        since = max(filter(None, (self.started_at, self.last_success_at)), default=None)
        late = since is None or app_now() - since > timedelta(minutes=3 * self.check_interval_minutes)
        return "failing" if late or self.task is None or self.task.done() else "ok"

    async def _run_scheduler(self) -> None:
        """Main loop: initial delay, then run every ``check_interval_minutes`` (monotonic)."""
        loop = asyncio.get_running_loop()
        next_tick = loop.time() + self.initial_delay_seconds
        interval = self.check_interval_minutes * 60
        while self.running:
            try:
                await asyncio.sleep(max(0.0, next_tick - loop.time()))
                if not self.running:
                    break
                await self._run_auto_absent_task()
                await self._purge_old_rows()
                await self._remind_borrowers()
                await self._queue_guardian_summaries()  # after the absences of the day
                await self._warm_reports()
            except asyncio.CancelledError:
                logger.info("Scheduler task cancelled")
                break
            except Exception:
                logger.exception("Error in scheduler loop")  # keep running
            next_tick += interval
            if next_tick < loop.time():  # fell behind (long run / suspend): skip missed ticks
                next_tick = loop.time() + interval
            self.next_run_at = app_now() + timedelta(seconds=max(0.0, next_tick - loop.time()))

    async def _run_auto_absent_task(self) -> None:
        """One auto-absent run on a fresh session (the job commits per session itself)."""
        self.last_run_at = app_now()
        try:
            async with AsyncSessionLocal() as db:
                result = await auto_absent_service.run(db, trigger="scheduler")
            self.last_success_at = app_now()
            self.last_result = {k: result.get(k) for k in (
                "job_run_id", "skipped", "sessions_materialized", "sessions_finalized", "new_records_created",
                "unrecorded_sessions")}
            if result.get("skipped"):
                logger.info("Auto-absent run skipped: %s", result["skipped"])
            else:
                logger.info("Auto-absent run: %s", result.get("message"))
        except Exception:
            logger.exception("Error running auto-absent task")

    async def _purge_old_rows(self) -> None:
        """Delete old login failures, ended sign-in sessions, finished emails and applicants' addresses."""
        try:
            async with AsyncSessionLocal() as db:
                await auth_sessions.purge_expired(db)
                await email_outbox.purge(db)
                await admissions.purge(db)
        except Exception:
            logger.exception("Error purging old rows")

    async def _remind_borrowers(self) -> None:
        """Library books that are due soon or overdue."""
        try:
            async with AsyncSessionLocal() as db:
                await library.send_reminders(db)
        except Exception:
            logger.exception("Error sending library reminders")

    async def _queue_guardian_summaries(self) -> None:
        """In the evening: one email for each guardian with news. Does nothing while email is off."""
        try:
            async with AsyncSessionLocal() as db:
                await email_outbox.queue_guardian_summaries(db)
        except Exception:
            logger.exception("Error queueing guardian summaries")

    async def _warm_reports(self) -> None:
        """At a large school: prepare the slow school-wide reports before somebody opens them."""
        try:
            async with AsyncSessionLocal() as db:
                await report_cache.warm(db)
        except Exception:
            logger.exception("Error preparing reports")


# Singleton instance
scheduler_service = SchedulerService()
