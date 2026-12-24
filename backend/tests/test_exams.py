"""Exams (DOMAIN_RULES §10b): timetable, rooms and seats, who may sit, and who sees what."""
from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy import select, text

from app.models import AuditLog, EnhancedNotification, ExamSeat

pytestmark = pytest.mark.integration

IN_CLASSES, IN_EXAMS = datetime(2025, 12, 1, 9, 0), datetime(2026, 1, 6, 9, 0)


@pytest.fixture
async def uni(client, db, factory, frozen_now, auth_headers):
    """Semester 1 has Maths and Physics, semester 2 has Chemistry. The exam period is January 5 to 16.
    Ana, Bim and Cho are in semester 1; Dev is in semester 2 and retakes Maths with semester 1."""
    class U:
        pass

    u = U()
    frozen_now(IN_CLASSES)
    u.faculty = await factory.faculty()
    u.maths, u.physics, u.chemistry = [await factory.subject(faculty=u.faculty) for _ in range(3)]
    u.ana, u.bim, u.cho, u.dev = [
        await factory.student(faculty=u.faculty, semester=s, enrolled_on=date(2025, 1, 1)) for s in (1, 1, 1, 2)]
    u.term = await factory.term(start_date="2025-09-01", end_date="2026-01-16", academic_year=2026,
                                exam_week_start="2026-01-05", exam_week_end="2026-01-16")
    u.teacher, u.other = await factory.teacher(faculty=u.faculty), await factory.teacher(faculty=u.faculty)
    for subject, semester, start, teacher in ((u.maths, 1, 9, u.teacher), (u.physics, 1, 10, None), (u.chemistry, 2, 9, None)):
        await factory.class_schedule(subject=subject, faculty=u.faculty, day_of_week="MONDAY", start_time=f"{start:02}:00",
                                     end_time=f"{start:02}:45", semester=semester, term=u.term, teacher=teacher)
    await factory.insert("subject_retakes", {"student_id": u.dev.id, "term_id": u.term.id, "faculty_id": u.faculty.id,
                                             "semester": 1, "subject_id": u.maths.id})
    u.admin = auth_headers(await factory.admin())
    u.reader = auth_headers(await factory.admin(permissions=["manage_results"]))
    await db.commit()

    async def room(name, capacity, **kw):
        res = await client.post("/api/exams/rooms", headers=u.admin, json={"name": name, "capacity": capacity, **kw})
        assert res.status_code == 200, res.text
        return res.json()["id"]

    async def save(subject, day="2026-01-07", start="10:00", end="13:00", rooms=(), semester=None, headers=None):
        rooms = [{"room_id": r} if isinstance(r, int) else {"room_id": r[0], "invigilator_id": r[1].id} for r in rooms]
        return await client.put("/api/exams", headers=headers or u.admin, json={
            "term_id": u.term.id, "faculty_id": u.faculty.id, "semester": semester or (2 if subject is u.chemistry else 1),
            "subject_id": subject.id, "exam_date": day, "start_time": start, "end_time": end, "rooms": rooms})

    async def saved(*args, **kw):
        res = await save(*args, **kw)
        assert res.status_code == 200, res.text
        return res.json()["id"]

    async def refused(*args, **kw):
        res = await save(*args, **kw)
        return res.status_code, res.json()["detail"]["code"]

    async def view(exam_id, headers=None):
        res = await client.get(f"/api/exams/{exam_id}", headers=headers or u.admin)
        return res.json() if res.status_code == 200 else res.status_code

    async def seats(exam_id):
        return {s["student_id"]: (s["room"], s["seat_no"]) for s in (await view(exam_id))["students"]}

    async def publish(**kw):
        return await client.post("/api/exams/publish", headers=u.admin, json={"term_id": u.term.id, **kw})

    async def mine(student):
        return (await client.get("/api/exams/me", headers=auth_headers(student))).json()["exams"]

    u.room, u.save, u.saved, u.refused, u.view, u.seats, u.publish, u.mine = room, save, saved, refused, view, seats, publish, mine
    u.headers = auth_headers
    return u


async def attend(factory, db, uni, student, present, absent):
    """Held Maths classes on Mondays from September 1."""
    for i in range(present + absent):
        day = date.fromordinal(date(2025, 9, 1).toordinal() + 7 * i)
        session = (await db.execute(text("SELECT id FROM class_sessions WHERE session_date = :d AND subject_id = :s"),
                                    {"d": day, "s": uni.maths.id})).scalar()
        if session is None:
            session = (await factory.insert("class_sessions", {
                "subject_id": uni.maths.id, "faculty_id": uni.faculty.id, "semester": 1, "session_date": day,
                "start_time": datetime(2025, 9, 1, 9).time(), "end_time": datetime(2025, 9, 1, 9, 45).time(),
                "term_id": uni.term.id, "status": "held"})).id
        await factory.attendance_record(student=student, subject=uni.maths, date=day, session_id=session,
                                        status="present" if i < present else "absent")
    await db.commit()


async def test_students_are_seated_across_rooms(client, uni):
    a, b = await uni.room("Hall A", 3), await uni.room("Hall B", 10)
    exam = await uni.saved(uni.maths, rooms=[b, a])
    everyone = sorted([uni.ana, uni.bim, uni.cho, uni.dev], key=lambda s: s.student_id)
    assert await uni.seats(exam) == dict(zip([s.id for s in everyone], [("Hall A", 1), ("Hall A", 2), ("Hall A", 3), ("Hall B", 1)]))
    assert {s["student_id"]: s["retake"] for s in (await uni.view(exam))["students"]}[uni.dev.id] is True

    # Another class in the same room at an overlapping time gets the seats that are left...
    params = {"exam_date": "2026-01-07", "start_time": "12:00", "end_time": "14:00"}
    free = {r["name"]: r["free"] for r in (await client.get("/api/exams/rooms", params=params, headers=uni.reader)).json()}
    assert free == {"Hall A": 0, "Hall B": 9}
    chemistry = await uni.saved(uni.chemistry, start="12:00", end="14:00", rooms=[b])
    assert await uni.seats(chemistry) == {uni.dev.id: ("Hall B", 2)}
    # ...and no overlap means the seats are free again.
    await uni.saved(uni.chemistry, start="13:00", end="14:00", rooms=[a])
    assert await uni.seats(chemistry) == {uni.dev.id: ("Hall A", 1)}


async def test_seats_that_are_still_possible_are_kept(client, db, factory, uni):
    a, b = await uni.room("Hall A", 2), await uni.room("Hall B", 10)
    exam = await uni.saved(uni.maths, rooms=[a, b])
    before = await uni.seats(exam)
    new = await factory.student(faculty=uni.faculty, semester=1, enrolled_on=date(2025, 1, 1), student_id="AAA-first")
    await db.commit()
    assert (await uni.seats(exam))[new.id] == (None, None)
    assert (await client.post(f"/api/exams/{exam}/seats", headers=uni.admin)).status_code == 200
    after = await uni.seats(exam)
    assert after.pop(new.id) == ("Hall B", 3)
    assert after == before
    await uni.saved(uni.maths, rooms=[b])  # those in Hall A move, the others stay
    moved = await uni.seats(exam)
    assert {s: seat for s, seat in moved.items() if seat == before.get(s)} == {
        s: seat for s, seat in before.items() if seat[0] == "Hall B"}
    assert len(set(moved.values())) == 5


async def test_rooms_that_are_too_small_change_nothing(db, uni):
    small, hall = await uni.room("Lab", 3), await uni.room("Hall", 4)
    assert await uni.refused(uni.maths, rooms=[small]) == (409, "not_enough_seats")
    assert (await db.execute(select(ExamSeat))).first() is None
    exam = await uni.saved(uni.maths, rooms=[hall])
    before = await uni.seats(exam)
    assert await uni.refused(uni.maths, start="09:00", rooms=[small]) == (409, "not_enough_seats")
    assert (await uni.view(exam))["start_time"] == "10:00:00" and await uni.seats(exam) == before


async def test_times_that_are_refused(client, factory, db, uni):
    await factory.holiday(start_date="2026-01-12")
    await db.commit()
    await uni.saved(uni.maths)
    assert await uni.refused(uni.physics, start="12:59", end="14:00") == (409, "class_busy")
    assert await uni.refused(uni.physics, day="2026-01-04") == (400, "outside_exam_period")
    assert await uni.refused(uni.physics, day="2026-01-12") == (409, "holiday")
    assert await uni.refused(uni.physics, start="13:00", end="13:00") == (400, "invalid_time")
    assert await uni.refused(uni.chemistry, semester=3) == (404, "class_not_found")
    assert await uni.refused(uni.physics, headers=uni.reader) == (403, "permission_required")
    assert (await uni.save(uni.physics, start="13:00", end="14:00")).status_code == 200


async def test_the_exam_period_has_to_be_set(db, uni):
    await db.execute(text("UPDATE semester_configurations SET exam_week_start = NULL, exam_week_end = NULL"))
    await db.commit()
    assert await uni.refused(uni.maths) == (409, "no_exam_period")


async def test_an_exam_that_started_is_fixed(client, frozen_now, uni):
    exam = await uni.saved(uni.maths, day="2026-01-06", start="09:00")
    frozen_now(IN_EXAMS)
    assert await uni.refused(uni.maths) == (409, "exam_over")
    res = await client.delete(f"/api/exams/{exam}", headers=uni.admin)
    assert (res.status_code, res.json()["detail"]["code"]) == (409, "exam_over")
    assert await uni.refused(uni.physics, day="2026-01-05") == (400, "in_the_past")


async def test_an_invigilator_is_in_one_room_at_a_time(uni):
    a, b = await uni.room("Hall A", 10), await uni.room("Hall B", 10)
    assert await uni.refused(uni.maths, rooms=[(a, uni.teacher), (b, uni.teacher)]) == (409, "invigilator_busy")
    await uni.saved(uni.maths, rooms=[(a, uni.teacher)])
    assert await uni.refused(uni.chemistry, rooms=[(b, uni.teacher)]) == (409, "invigilator_busy")
    await uni.saved(uni.chemistry, rooms=[(a, uni.teacher)])  # two exams sharing the room


async def test_who_may_sit(client, db, factory, uni):
    await attend(factory, db, uni, uni.ana, 3, 1)  # 75%: just enough
    await attend(factory, db, uni, uni.bim, 2, 2)
    exam = await uni.saved(uni.maths, rooms=[await uni.room("Hall", 10)])

    async def standing():
        return {s["student_id"]: (s["allowed"], s["basis"], s["percentage"]) for s in (await uni.view(exam))["students"]}

    async def decide(student, headers=None, **body):
        res = await client.put(f"/api/exams/{exam}/students/{student.id}", headers=headers or uni.admin, json=body)
        return res.status_code

    assert await standing() == {
        uni.ana.id: (True, "attendance", 75.0), uni.bim.id: (False, "attendance", 50.0),
        uni.cho.id: (True, "no_attendance", None), uni.dev.id: (True, "retake", None)}
    assert await decide(uni.bim, headers=uni.reader, allowed=True, reason="Ill in October") == 403
    assert await decide(uni.bim, allowed=True, reason=" ") == 400
    assert await decide(uni.bim, allowed=True, reason="Ill in October") == 200
    assert await decide(uni.dev, allowed=False, reason="Suspended") == 200
    after = await standing()
    assert after[uni.bim.id] == (True, "decision", 50.0) and after[uni.dev.id] == (False, "decision", None)
    assert await decide(uni.bim) == 200
    assert (await standing())[uni.bim.id] == (False, "attendance", 50.0)
    summaries = (await db.execute(select(AuditLog.action).where(AuditLog.entity_type == "exam_decision").order_by(AuditLog.id))).scalars().all()
    assert summaries == ["created", "created", "deleted"]


async def test_the_admit_card_names_the_student(client, db, uni):
    await db.execute(text("UPDATE students SET name = NULL"))  # the account has the name then
    await db.commit()
    student = (await client.get("/api/exams/me", headers=uni.headers(uni.ana))).json()["student"]
    assert student == {"name": uni.ana.user.full_name, "student_number": uni.ana.student_id,
                       "faculty_name": uni.faculty.name, "semester": 1}


async def test_students_see_published_exams_only(client, db, uni):
    hall = await uni.room("Hall", 10)
    await uni.saved(uni.maths, rooms=[hall])
    await uni.saved(uni.chemistry, day="2026-01-08", rooms=[hall])
    assert await uni.mine(uni.ana) == []
    assert (await uni.publish(semester=1)).json() == {"published": 1}
    [maths] = await uni.mine(uni.ana)
    assert (maths["exam_date"], maths["room"], maths["retake"], maths["allowed"]) == ("2026-01-07", "Hall", False, True)
    assert [(e["subject_name"], e["retake"]) for e in await uni.mine(uni.dev)] == [(uni.maths.name, True)]
    assert (await uni.publish()).json() == {"published": 1}
    assert [(e["subject_name"], e["retake"]) for e in await uni.mine(uni.dev)] == [
        (uni.maths.name, True), (uni.chemistry.name, False)]
    assert (await uni.publish()).status_code == 409

    async def told():
        rows = await db.execute(select(EnhancedNotification.title, EnhancedNotification.target_semester,
                                       EnhancedNotification.target_user_id).order_by(EnhancedNotification.id))
        return [tuple(r) for r in rows]

    published = [("Exam timetable published", 1, None), ("Exam timetable published", None, uni.dev.user.id),
                 ("Exam timetable published", 2, None)]
    assert await told() == published
    await uni.saved(uni.maths, rooms=[hall])  # nothing moved, nobody told
    assert await told() == published
    maths_id = await uni.saved(uni.maths, day="2026-01-09", rooms=[hall])
    await client.delete(f"/api/exams/{maths_id}", headers=uni.admin)
    assert [t for t, *_ in (await told())[3:]] == ["Exam moved"] * 2 + ["Exam cancelled"] * 2
    assert await uni.mine(uni.ana) == []


async def test_a_retake_can_clash_with_the_own_class(uni):
    hall = await uni.room("Hall", 10)
    maths = await uni.saved(uni.maths, rooms=[hall])
    chemistry = await uni.saved(uni.chemistry, start="12:00", end="14:00", rooms=[hall])

    async def clashes(exam):
        return {s["student_id"]: s["clash"] for s in (await uni.view(exam))["students"] if s["clash"]}

    assert await clashes(maths) == {uni.dev.id: uni.chemistry.name}
    assert await clashes(chemistry) == {uni.dev.id: uni.maths.name}


async def test_what_teachers_see(client, uni):
    a, b = await uni.room("Hall A", 3), await uni.room("Hall B", 3)
    exam = await uni.saved(uni.maths, rooms=[a, (b, uni.other)])
    teacher, watcher = uni.headers(uni.teacher), uni.headers(uni.other)
    assert await uni.view(exam, teacher) == 404  # a draft
    await uni.publish()
    own = await uni.view(exam, teacher)
    assert len(own["students"]) == 4 and not own["can_edit"] and not own["can_decide"]
    watched = await uni.view(exam, watcher)
    assert [r["name"] for r in watched["rooms"]] == ["Hall B"]
    assert [(s["seat_no"], s["allowed"], s["basis"], s["percentage"]) for s in watched["students"]] == [(1, True, None, None)]
    other_exam = await uni.saved(uni.chemistry, day="2026-01-08")
    await uni.publish()
    assert await uni.view(other_exam, teacher) == 404

    async def listed(headers):
        rows = (await client.get("/api/exams/teaching", headers=headers)).json()
        return [(r["id"], r["teaches"], r["watches_room"]) for r in rows]

    assert await listed(teacher) == [(exam, True, None)]
    assert await listed(watcher) == [(exam, False, "Hall B")]


async def test_the_class_list(client, uni):
    await uni.saved(uni.maths, rooms=[await uni.room("Hall", 10)])

    async def classes(**params):
        return (await client.get("/api/exams/classes", params=params, headers=uni.reader)).json()

    page = await classes()
    assert page["counts"] == {"not_scheduled": 2, "draft": 1, "published": 0} and page["total"] == 3
    assert (page["classes"][0]["subject_id"], page["classes"][0]["rooms"]) == (uni.maths.id, ["Hall"])
    assert page["terms"][0]["exam_start"] == "2026-01-05"
    waiting = await classes(status="not_scheduled", semester=1)
    assert (waiting["total"], [c["subject_id"] for c in waiting["classes"]]) == (1, [uni.physics.id])


async def test_rooms(client, uni):
    hall, spare = await uni.room("Hall", 10), await uni.room("Spare", 5)
    exam = await uni.saved(uni.maths, rooms=[hall])

    async def change(room, **body):
        res = await client.put(f"/api/exams/rooms/{room}", headers=uni.admin, json=body)
        return res.status_code if res.status_code == 200 else res.json()["detail"]["code"]

    assert await change(spare, name="HALL", capacity=5) == "room_exists"
    assert await change(hall, name="Hall", capacity=3) == "seats_in_use"
    assert await change(hall, name="Hall", capacity=4, is_active=False) == 200
    assert (await uni.save(uni.maths, rooms=[hall])).status_code == 200  # an exam keeps its room
    assert await uni.refused(uni.chemistry, rooms=[hall]) == (409, "room_off")
    used = await client.delete(f"/api/exams/rooms/{hall}", headers=uni.admin)
    assert (used.status_code, used.json()["detail"]["code"]) == (409, "room_in_use")
    assert (await client.delete(f"/api/exams/rooms/{spare}", headers=uni.reader)).status_code == 403
    assert (await client.delete(f"/api/exams/rooms/{spare}", headers=uni.admin)).status_code == 200
    assert (await client.delete(f"/api/exams/{exam}", headers=uni.admin)).status_code == 200
    assert (await client.delete(f"/api/exams/rooms/{hall}", headers=uni.admin)).status_code == 200


async def test_no_class_list_before_the_term_starts(client, frozen_now, uni):
    frozen_now(datetime(2025, 8, 1, 9, 0))
    hall = await uni.room("Hall", 1)
    exam = await uni.saved(uni.maths, rooms=[hall])  # the size can't be checked yet
    view = await uni.view(exam)
    assert (view["term_started"], view["students"]) == (False, [])
    frozen_now(IN_CLASSES)
    res = await client.post(f"/api/exams/{exam}/seats", headers=uni.admin)
    assert (res.status_code, res.json()["detail"]["code"]) == (409, "not_enough_seats")


async def test_finding_an_invigilator(client, db, factory, uni):
    gone = await factory.teacher(faculty=uni.faculty, full_name="Gita Gone")
    gita = await factory.teacher(faculty=uni.faculty, full_name="Gita Rai")
    await db.execute(text("UPDATE users SET is_active = false WHERE id = :id"), {"id": gone.user.id})
    await db.commit()
    found = (await client.get("/api/teachers/", params={"search": "gita"}, headers=uni.admin)).json()
    assert [t["id"] for t in found] == [gita.id]
