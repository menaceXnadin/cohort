"""GET /api/health: what an outside monitor asks every few minutes."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import pytest

from app.core.config import settings
from app.services import backup
from app.services.scheduler_service import SchedulerService

pytestmark = pytest.mark.integration


async def test_health_reports_what_is_wrong(app, client, tmp_path, monkeypatch):
    import app.main as main

    res = await client.get("/api/health")
    assert (res.status_code, res.json()) == (200, {"status": "ok", "checks": {"database": "ok", "scheduler": "off", "backup": "off"}})

    monkeypatch.setattr(settings, "backup_max_age_hours", 30)
    monkeypatch.setattr(settings, "backup_dir", str(tmp_path))
    res = await client.get("/api/health")
    assert (res.status_code, res.json()["checks"]["backup"]) == (503, "late")
    (tmp_path / backup.STATUS_FILE).write_text("not json")
    assert (await client.get("/api/health")).json()["checks"]["backup"] == "failed"

    def unreachable():
        raise OSError("secret-host refused")

    monkeypatch.setattr(main, "AsyncSessionLocal", unreachable)
    res = await client.get("/api/health")
    assert (res.status_code, res.json()["checks"]["database"]) == (503, "failing")
    assert "secret-host" not in res.text


async def test_scheduler_health(frozen_now):
    scheduler = SchedulerService()
    assert scheduler.health() == "off"
    scheduler.enabled = True
    assert scheduler.health() == "failing"  # never started
    frozen_now(datetime(2026, 9, 1, 10))
    await scheduler.start()
    try:
        assert scheduler.health() == "ok"
        frozen_now(datetime(2026, 9, 1, 10, 31))
        assert scheduler.health() == "failing"  # no run has finished
        scheduler.last_success_at = scheduler.started_at + timedelta(minutes=20)
        assert scheduler.health() == "ok"
    finally:
        await scheduler.stop()
    await asyncio.sleep(0)
    assert scheduler.health() == "failing"
