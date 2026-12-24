"""``services/report_cache.py``: live figures for small schools, prepared reports for large ones."""
from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest
from sqlalchemy import text

from app.services import report_cache
from app.services.domain_errors import DomainError


@pytest.fixture
async def large(monkeypatch):
    async def yes(db):
        return True

    monkeypatch.setattr(report_cache, "is_large_school", yes)
    monkeypatch.setattr(report_cache, "_warm", [])
    report_cache.clear()
    yield
    await _settled()  # a refresh still running would end up in the next test
    report_cache.clear()


def _counter():
    calls = []

    async def build(db):
        calls.append((await db.execute(text("SHOW work_mem"))).scalar())
        return {"n": len(calls)}

    return calls, build


def _age(seconds):
    for kept in report_cache._reports.values():
        kept.built_at -= seconds


async def _settled():
    while report_cache._building:
        await asyncio.wait(list(report_cache._building.values()))
        await asyncio.sleep(0)


async def test_small_school_is_always_live(db):
    calls, build = _counter()
    assert not await report_cache.is_large_school(db)
    first = await report_cache.report(db, ("x",), build)
    assert (first["n"], first["refreshing"]) == (1, False) and first["as_of"]
    assert (await report_cache.report(db, ("x",), build))["n"] == 2


async def test_kept_then_shown_while_a_new_one_is_built(db, large, monkeypatch):
    calls, build = _counter()
    first = await report_cache.report(db, ("x",), build)
    again = await report_cache.report(db, ("x",), build)
    assert first == again and again["n"] == 1 and again["refreshing"] is False
    assert calls == ["64MB"]  # its own connection, with more memory
    assert (await report_cache.report(db, ("y",), build))["n"] == 2  # another report

    _age(report_cache.FRESH_SECONDS)
    old = await report_cache.report(db, ("x",), build)
    assert (old["n"], old["refreshing"]) == (1, True)
    await _settled()
    new = await report_cache.report(db, ("x",), build)
    assert (new["n"], new["refreshing"]) == (3, False)

    _age(report_cache.USABLE_SECONDS)  # too old to show at all
    assert (await report_cache.report(db, ("x",), build))["n"] == 4


async def test_waiting_visitors_share_one_build(large):
    calls, build = _counter()
    tasks = [report_cache._start(("x",), build) for _ in range(5)]
    assert len(set(tasks)) == 1
    await tasks[0]
    assert len(calls) == 1


async def test_a_failed_build_is_not_kept(db, large, monkeypatch):
    calls, build = _counter()

    async def broken(db):
        raise DomainError("term_not_found", "Term not found", http_status=404)

    with pytest.raises(DomainError):
        await report_cache.report(db, ("x",), broken)
    await report_cache.report(db, ("x",), build)
    _age(report_cache.FRESH_SECONDS)
    assert (await report_cache.report(db, ("x",), broken))["n"] == 1  # the old one stays
    await _settled()
    assert (await report_cache.report(db, ("x",), build))["n"] == 1


async def test_new_attendance_rules_are_used_at_once(db, large, monkeypatch):
    calls, build = _counter()
    await report_cache.report(db, ("x",), build)
    policy = replace(await report_cache.get_attendance_policy(db), minimum_percentage=61.0)

    async def changed(db):
        return policy

    monkeypatch.setattr(report_cache, "get_attendance_policy", changed)
    assert (await report_cache.report(db, ("x",), build))["n"] == 2


async def test_warm_reports_are_ready_and_rebuilt_only_when_old(db, large, monkeypatch):
    calls, build = _counter()
    report_cache.keep_warm(("x",), build)
    await report_cache.warm(db)
    await report_cache.warm(db)
    assert (await report_cache.report(db, ("x",), build))["n"] == 1
    _age(report_cache.WARM_SECONDS)
    await report_cache.warm(db)
    assert len(calls) == 2


async def test_the_least_recent_reports_are_dropped(db, large, monkeypatch):
    monkeypatch.setattr(report_cache, "MAX_REPORTS", 2)
    _, build = _counter()
    for name in "xyz":
        await report_cache.report(db, (name,), build)
    assert [key[0] for key in report_cache._reports] == ["y", "z"]


async def test_endpoints_say_when_they_were_counted(client, factory, auth_headers):
    headers = auth_headers(await factory.admin())
    for url in ("/api/analytics/subject-wise", "/api/analytics/top-performers", "/api/analytics/insights",
                "/api/analytics/class-averages", "/api/attendance/summary", "/api/streaks-badges/leaderboard"):
        res = await client.get(url, headers=headers)
        assert res.status_code == 200, (url, res.text)
        assert res.json()["as_of"] and res.json()["refreshing"] is False, url
