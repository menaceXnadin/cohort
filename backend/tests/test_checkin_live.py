"""The live side of a class check-in (docs/system/face-verification.md §3, §9): the student's
place in the line for the face engine, and the class count for the teacher."""
from __future__ import annotations

import asyncio
import threading
from datetime import date, datetime

import anyio
import pytest
from sqlalchemy import text

from app.services import face_queue

MONDAY = date(2025, 3, 3)


@pytest.fixture(autouse=True)
def empty_line(monkeypatch):
    monkeypatch.setattr(face_queue, "_jobs", {})
    monkeypatch.setattr(face_queue, "_seconds_per_frame", None)
    monkeypatch.setattr(face_queue.settings, "face_max_concurrency", 2)


# ============================================================================ the line


async def test_line_moves_first_come_first_served():
    limiter = anyio.CapacityLimiter(2)
    gates = {owner: threading.Event() for owner in (1, 2, 3, 4)}

    async def check_in(owner: int):
        with face_queue.join(6, owner) as job:
            return await anyio.to_thread.run_sync(job.run, lambda: gates[owner].wait(5), limiter=limiter)

    async def until(owner: int, state: str):
        for _ in range(200):
            if face_queue.progress(owner)["state"] == state:
                return
            await asyncio.sleep(0.01)
        raise AssertionError(f"{owner} never became {state}: {face_queue.progress(owner)}")

    tasks = {}
    try:
        for owner in gates:
            tasks[owner] = asyncio.create_task(check_in(owner))
            await until(owner, "checking" if owner <= 2 else "waiting")
        assert face_queue.progress(3) == {"state": "waiting", "ahead": 0, "estimated_seconds": None}
        assert face_queue.progress(4)["ahead"] == 1

        gates[1].set()
        await until(3, "checking")
        after = face_queue.progress(4)
        assert after["state"] == "waiting" and after["ahead"] == 0
        assert after["estimated_seconds"] >= 0  # known once a job has finished
        assert face_queue.progress(1)["state"] == "idle"
    finally:
        for gate in gates.values():
            gate.set()
        await asyncio.gather(*tasks.values())
    assert face_queue._jobs == {}


def test_estimate_covers_everything_before_and_the_own_check(monkeypatch):
    monkeypatch.setattr(face_queue, "_seconds_per_frame", 0.5)
    with face_queue.join(6, 1) as running, face_queue.join(4), face_queue.join(6, 3):
        running.started = True
        # 16 frames at half a second each, two at a time
        assert face_queue.progress(3) == {"state": "waiting", "ahead": 1, "estimated_seconds": 4}


def test_a_failed_check_leaves_the_line():
    with pytest.raises(RuntimeError):
        with face_queue.join(6, 1):
            raise RuntimeError("engine")
    assert face_queue.progress(1)["state"] == "idle"


# ============================================================================ endpoints


@pytest.fixture
async def world(db, factory, frozen_now):
    await db.execute(text(
        "UPDATE system_settings SET value = value - 'tracking_start_date' WHERE key = 'attendance_policy'"))
    fac = await factory.faculty(name="Faculty F")
    teacher, stranger = await factory.teacher(faculty=fac), await factory.teacher(faculty=fac)
    alpha = await factory.subject(faculty=fac, name="Alpha")
    await factory.class_schedule(subject=alpha, faculty=fac, day_of_week="MONDAY", start_time="09:00",
                                 end_time="10:00", semester=1, teacher=teacher)
    await factory.term(start_date=date(2025, 1, 6), end_date=date(2025, 5, 30))
    students = [await factory.student(faculty=fac, semester=1, enrolled_on=date(2025, 1, 1)) for _ in range(5)]
    await factory.student(faculty=fac, semester=2, enrolled_on=date(2025, 1, 1))  # another class
    admin = await factory.admin()
    await db.commit()
    frozen_now(datetime(2025, 3, 3, 9, 5))

    from app.services.class_sessions import ensure_sessions_for

    session = (await ensure_sessions_for(db, session_date=MONDAY, faculty_id=fac.id, semester=1))[0]
    await db.commit()

    class W:
        pass

    w = W()
    w.__dict__.update(teacher=teacher, stranger=stranger, admin=admin, students=students, sid=session.id,
                      url=f"/api/attendance/sessions/{session.id}/checkin-count")
    return w


async def test_progress_shows_only_the_own_check_in(client, world, auth_headers):
    url = "/api/face-recognition/checkin-progress"
    mine, other = world.students[:2]
    with face_queue.join(6), face_queue.join(6, mine.id):
        body = (await client.get(url, headers=auth_headers(mine))).json()
        assert body == {"state": "waiting", "ahead": 1, "estimated_seconds": None}
        assert (await client.get(url, headers=auth_headers(other))).json()["state"] == "idle"
    assert (await client.get(url, headers=auth_headers(mine))).json()["state"] == "idle"
    assert (await client.get(url, headers=auth_headers(world.teacher))).status_code == 403


async def test_count_follows_the_register(client, db, world, auth_headers):
    headers = auth_headers(world.teacher)
    empty = {"session_id": world.sid, "roster_size": 5, "checked_in": 0, "late": 0, "on_leave": 0}
    assert (await client.get(world.url, headers=headers)).json() == empty

    await db.execute(text(
        "INSERT INTO leave_requests (student_id, start_date, end_date, reason, status, leave_type) "
        "VALUES (:s, :d, :d, 'Ill', 'approved', 'sick')"), {"s": world.students[4].id, "d": MONDAY})
    await db.commit()
    marks = zip(world.students, ("present", "late", "absent"))
    res = await client.post(f"/api/attendance/sessions/{world.sid}/register", headers=auth_headers(world.admin),
                            json={"entries": [{"student_id": s.id, "status": m} for s, m in marks],
                                  "confirm_held": True})
    assert res.status_code == 200, res.text
    assert (await client.get(world.url, headers=headers)).json() == {
        **empty, "checked_in": 2, "late": 1, "on_leave": 1}


async def test_count_guard(client, world, auth_headers):
    assert (await client.get(world.url, headers=auth_headers(world.admin))).status_code == 200
    res = await client.get(world.url, headers=auth_headers(world.stranger))
    assert res.status_code == 403 and res.json()["detail"]["code"] == "not_session_teacher"
    assert (await client.get(world.url, headers=auth_headers(world.students[0]))).status_code == 403
