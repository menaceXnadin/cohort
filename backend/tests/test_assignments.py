"""Assignments (DOMAIN_RULES §12): setting work, handing in, marking, and who sees what."""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pytest
from sqlalchemy import select, text

from app.core.config import settings
from app.models import AuditLog, EnhancedNotification

pytestmark = pytest.mark.integration

URL = "/api/assignments"
NOW = datetime(2025, 12, 1, 9, 0)
DUE = "2025-12-08T17:00"
AFTER_DUE = datetime(2025, 12, 8, 17, 1)


@pytest.fixture
async def uni(client, db, factory, frozen_now, auth_headers, tmp_path, monkeypatch):
    """Ana and Bo are in semester 1; Dev is in semester 2 and retakes Maths with semester 1.
    `teacher` teaches Maths and `other` Physics, both to semester 1."""
    class U:
        pass

    u = U()
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    monkeypatch.setattr(settings, "max_file_size", 1000)
    u.folder, u.clock = Path(tmp_path), frozen_now(NOW)
    u.faculty = await factory.faculty()
    u.maths, u.physics = [await factory.subject(faculty=u.faculty) for _ in range(2)]
    u.ana, u.bo, u.dev = [await factory.student(faculty=u.faculty, semester=s, full_name=n, enrolled_on=date(2025, 1, 1))
                          for n, s in (("Ana", 1), ("Bo", 1), ("Dev", 2))]
    u.autumn = await factory.term(start_date="2025-09-01", end_date="2026-01-16", academic_year=2026)
    u.spring = await factory.term(start_date="2026-02-01", end_date="2026-06-15", academic_year=2026, semester_number=2)
    u.teacher, u.other = await factory.teacher(faculty=u.faculty), await factory.teacher(faculty=u.faculty)
    for subject, start, teacher, term in ((u.maths, 9, u.teacher, u.autumn), (u.physics, 10, u.other, u.autumn),
                                          (u.physics, 9, u.teacher, u.spring)):
        await factory.class_schedule(subject=subject, faculty=u.faculty, day_of_week="MONDAY", start_time=f"{start:02}:00",
                                     end_time=f"{start:02}:45", semester=1, term=term, teacher=teacher)
    await factory.insert("subject_retakes", {"student_id": u.dev.id, "term_id": u.autumn.id, "faculty_id": u.faculty.id,
                                             "semester": 1, "subject_id": u.maths.id})
    u.admin, u.reader = auth_headers(await factory.admin()), auth_headers(await factory.admin(permissions=["manage_results"]))
    u.t, u.o, u.a, u.b, u.d = [auth_headers(p) for p in (u.teacher, u.other, u.ana, u.bo, u.dev)]
    await db.commit()

    def key(subject=None, term=None):
        return {"term_id": (term or u.autumn).id, "faculty_id": u.faculty.id, "semester": 1, "subject_id": (subject or u.maths).id}

    async def add(headers=None, *, file=None, where=None, **over):
        data = {**(where or key()), "title": "Essay", "due_at": DUE, "max_marks": "20", **over}
        return await client.post(URL, headers=headers or u.t, data={k: str(v) for k, v in data.items() if v is not None},
                                 files={"file": file} if file else None)

    async def added(**kw):
        res = await add(**kw)
        assert res.status_code == 200, res.text
        return res.json()["id"]

    async def hand_in(a, headers=None, *names, text="My answer", keep=(), content=b"work"):
        return await client.post(f"{URL}/{a}/submission", headers=headers or u.a, data={"text": text, "keep": [str(k) for k in keep]},
                                 files=[("files", (n, content)) for n in names] or None)

    async def mark(a, student=None, headers=None, seen="current", **body):
        student = student or u.ana
        if seen == "current":
            work = (await client.get(f"{URL}/{a}/submissions/{student.id}", headers=u.t)).json()["submission"]
            seen = work and work["submitted_at"]
        return await client.put(f"{URL}/{a}/submissions/{student.id}/mark", headers=headers or u.t,
                                json={"marks": 15, "feedback": "Good", "seen_submitted_at": seen, **body})

    async def mine(headers=None, **params):
        res = await client.get(f"{URL}/me", headers=headers or u.a, params=params)
        assert res.status_code == 200, res.text
        return {a["id"]: a for s in res.json()["subjects"] for a in s["assignments"]}

    async def roster(a, headers=None):
        res = await client.get(f"{URL}/{a}/submissions", headers=headers or u.t)
        assert res.status_code == 200, res.text
        return {s["name"]: s for s in res.json()["students"]}

    u.key, u.add, u.added, u.hand_in, u.mark, u.mine, u.roster = key, add, added, hand_in, mark, mine, roster
    u.files = lambda: [p for p in u.folder.rglob("*") if p.is_file()]
    return u


def code(res):
    return res.status_code, res.json()["detail"]["code"]


async def test_from_setting_the_work_to_the_mark(client, db, uni):
    a = await uni.added(instructions="Two pages", file=("Task.pdf", b"task"))
    seen = (await uni.mine())[a]
    assert seen["due_at"] == "2025-12-08T17:00:00+05:45" and seen["can_hand_in"] and seen["submission"] is None
    assert (await client.get(f"{URL}/{a}/file", headers=uni.a)).content == b"task"
    assert (await uni.hand_in(a, None, "Essay.pdf", "Notes.txt")).status_code == 200

    rows = await uni.roster(a)
    assert list(rows) == ["Ana", "Bo", "Dev"]  # Dev retakes the subject
    assert rows["Ana"]["submitted_at"] and rows["Ana"]["files"] == 2 and not rows["Ana"]["late"] and rows["Bo"]["submitted_at"] is None
    view = (await client.get(URL, headers=uni.t, params=uni.key())).json()
    assert view["students"] == 3
    assert [(x["handed_in"], x["to_mark"], x["marked"]) for x in view["assignments"]] == [(1, 1, 0)]
    work = (await client.get(f"{URL}/{a}/submissions/{uni.ana.id}", headers=uni.t)).json()
    assert work["submission"]["text"] == "My answer" and work["mark"] is None
    res = await client.get(f"{URL}/files/{work['submission']['files'][0]['id']}", headers=uni.t)
    assert res.content == b"work" and res.headers["content-disposition"].startswith("attachment")

    assert (await uni.mark(a, marks=17.5)).status_code == 200
    seen = (await uni.mine())[a]
    assert seen["mark"]["marks"] == 17.5 and seen["mark"]["feedback"] == "Good" and not seen["can_hand_in"]
    view = (await client.get(URL, headers=uni.t, params=uni.key())).json()
    assert [(x["handed_in"], x["to_mark"], x["marked"]) for x in view["assignments"]] == [(1, 0, 1)]
    log = (await db.execute(select(AuditLog.summary).where(AuditLog.entity_type.like("assignment%")).order_by(AuditLog.id))).scalars().all()
    assert log == ["Added assignment Essay", f"Added assignment marks of Ana ({uni.ana.student_id}), Essay"]


async def test_only_the_people_of_the_class(client, uni):
    a = await uni.added(file=("Task.pdf", b"task"))
    await uni.hand_in(a, None, "Essay.pdf")
    file_id = (await uni.mine())[a]["submission"]["files"][0]["id"]
    for headers, status in ((uni.a, 200), (uni.t, 200), (uni.admin, 200), (uni.reader, 200), (uni.b, 404), (uni.o, 403)):
        assert (await client.get(f"{URL}/files/{file_id}", headers=headers)).status_code == status
    physics = await uni.added(headers=uni.o, where=uni.key(uni.physics))
    assert set(await uni.mine(uni.d)) == {a}  # the retaken subject only
    assert code(await uni.hand_in(physics, uni.d)) == (404, "assignment_not_found")
    assert (await uni.hand_in(a, uni.d)).status_code == 200
    body = {"title": "X", "due_at": DUE}
    for headers, answer in ((uni.o, "not_your_class"), (uni.reader, "permission_required")):
        assert code(await uni.add(headers)) == (403, answer)
        assert code(await client.put(f"{URL}/{a}", headers=headers, json=body)) == (403, answer)
        assert code(await uni.mark(a, headers=headers)) == (403, answer)
    for path in (f"{a}/submissions", f"{a}/submissions/{uni.ana.id}"):
        assert (await client.get(f"{URL}/{path}", headers=uni.a)).status_code == 403
        assert code(await client.get(f"{URL}/{path}", headers=uni.o)) == (403, "not_your_class")
    assert code(await uni.mark(physics, uni.dev, headers=uni.o, seen=None)) == (404, "student_not_in_class")


async def test_handing_in_again_replaces_the_work(client, uni):
    a = await uni.added()
    await uni.hand_in(a, None, "One.pdf", "Two.pdf")
    one, two = (await uni.mine())[a]["submission"]["files"]
    assert (await uni.hand_in(a, None, "Three.pdf", text="Better", keep=[two["id"]])).status_code == 200
    now = (await uni.mine())[a]["submission"]
    assert [f["file_name"] for f in now["files"]] == ["Two.pdf", "Three.pdf"] and now["text"] == "Better"
    assert len(uni.files()) == 2 and (await client.get(f"{URL}/files/{one['id']}", headers=uni.a)).status_code == 404


async def test_what_can_be_handed_in(uni):
    a = await uni.added()
    assert code(await uni.hand_in(a, text=" ")) == (422, "nothing_to_hand_in")
    assert code(await uni.hand_in(a, None, "x.exe")) == (422, "file_type_not_allowed")
    assert code(await uni.hand_in(a, None, "ok.pdf", "x.exe")) == (422, "file_type_not_allowed")
    assert code(await uni.hand_in(a, None, *[f"{n}.pdf" for n in range(6)])) == (422, "too_many_files")
    assert code(await uni.hand_in(a, None, "a.pdf", "b.pdf", content=b"x" * 600)) == (413, "file_too_large")
    assert code(await uni.hand_in(a, text="x" * 20_001)) == (422, "text_too_long")
    assert uni.files() == [] and (await uni.mine())[a]["submission"] is None  # refused work leaves nothing behind
    await uni.hand_in(a, None, "a.pdf", content=b"x" * 600)
    kept = (await uni.mine())[a]["submission"]["files"][0]["id"]
    assert code(await uni.hand_in(a, None, "b.pdf", content=b"x" * 600, keep=[kept])) == (413, "file_too_large")
    assert len(uni.files()) == 1


async def test_the_due_time(uni):
    late_ok, strict = await uni.added(), await uni.added(allow_late="false")
    uni.clock.set(datetime(2025, 12, 8, 17, 0, 59))
    assert (await uni.hand_in(strict)).status_code == 200
    assert (await uni.mine())[strict]["submission"]["late"] is False
    uni.clock.set(AFTER_DUE)
    assert code(await uni.hand_in(strict, uni.b)) == (409, "too_late")
    assert code(await uni.hand_in(strict)) == (409, "too_late")
    assert (await uni.hand_in(late_ok)).status_code == 200
    assert (await uni.roster(late_ok))["Ana"]["late"] is True
    uni.clock.set(datetime(2026, 1, 17, 9, 0))
    assert code(await uni.hand_in(late_ok, uni.b)) == (409, "term_closed")
    assert (await uni.mark(late_ok)).status_code == 200  # between the terms the teacher can still mark
    uni.clock.set(datetime(2026, 2, 16, 9, 0))
    assert code(await uni.mark(late_ok)) == (409, "term_closed")


async def test_marking_rules(client, uni):
    a, comments = await uni.added(), await uni.added(max_marks=None)
    for marks in (None, -1, 20.5):
        assert (await uni.mark(a, marks=marks)).status_code == 422
    assert code(await uni.mark(comments)) == (422, "invalid_marks")
    assert (await uni.mark(comments, marks=None)).status_code == 200
    assert (await uni.mark(a, uni.bo, marks=0)).status_code == 200  # nothing handed in, or on paper
    assert code(await uni.hand_in(a, uni.b)) == (409, "already_marked")

    # The student hands in again while the teacher reads the first version.
    await uni.hand_in(a)
    first = (await uni.mine())[a]["submission"]["submitted_at"]
    uni.clock.set(datetime(2025, 12, 1, 10, 0))
    await uni.hand_in(a, text="Second")
    assert code(await uni.mark(a, seen=first)) == (409, "submission_changed")
    assert (await uni.mark(a)).status_code == 200
    url = f"{URL}/{a}/submissions/{uni.ana.id}/mark"
    assert (await client.delete(url, headers=uni.t)).status_code == 200
    assert code(await client.delete(url, headers=uni.t)) == (404, "not_marked")
    assert (await uni.hand_in(a, text="Third")).status_code == 200


async def test_changing_and_deleting(client, uni):
    a = await uni.added(file=("Task.pdf", b"task"))
    body = {"title": "Essay 2", "instructions": "", "due_at": "2025-12-10T12:00", "allow_late": False, "max_marks": 10}
    assert (await client.put(f"{URL}/{a}", headers=uni.t, json=body)).status_code == 200
    assert (await uni.mine())[a]["due_at"].startswith("2025-12-10T12:00")
    await uni.mark(a, marks=9)
    for new in (5, None):
        assert code(await client.put(f"{URL}/{a}", headers=uni.t, json={**body, "max_marks": new})) == (409, "already_marked")
    uni.clock.set(datetime(2025, 12, 20, 9, 0))  # a past due time may stay as it is
    assert (await client.put(f"{URL}/{a}", headers=uni.t, json={**body, "title": "Fixed"})).status_code == 200
    assert code(await client.put(f"{URL}/{a}", headers=uni.t, json={**body, "due_at": "2025-12-11T12:00"})) == (422, "due_in_the_past")
    assert code(await client.delete(f"{URL}/{a}", headers=uni.t)) == (409, "has_submissions")
    unused = await uni.added(due_at="2025-12-28T12:00", file=("Other.pdf", b"other"))
    assert (await client.delete(f"{URL}/{unused}", headers=uni.t)).status_code == 200
    assert len(uni.files()) == 1


async def test_what_can_be_set(client, uni):
    for over, answer in (({"due_at": "2025-12-01T08:00"}, "due_in_the_past"), ({"due_at": "2026-01-17T08:00"}, "due_outside_term"),
                         ({"title": " "}, "invalid_title"), ({"max_marks": "0"}, "invalid_max_marks")):
        assert code(await uni.add(**over)) == (422, answer)
    assert code(await uni.add(file=("x.exe", b"x"))) == (422, "file_type_not_allowed")
    assert uni.files() == []
    page = (await client.get(f"{URL}/classes", headers=uni.t)).json()
    assert [(c["subject_id"], c["assignments"]) for c in page["classes"]] == [(uni.maths.id, 0)]


async def test_students_are_told(db, client, uni):
    async def notices():
        rows = (await db.execute(select(EnhancedNotification).order_by(EnhancedNotification.id))).scalars().all()
        return [(n.title.split(" in ")[0], n.target_user_id) for n in rows]

    a = await uni.added()
    new = [("New assignment", None), ("New assignment", uni.dev.user_id)]
    assert await notices() == new
    body = {"title": "Essay", "due_at": DUE, "max_marks": 20}
    await client.put(f"{URL}/{a}", headers=uni.t, json={**body, "title": "Same time"})
    assert await notices() == new
    await client.put(f"{URL}/{a}", headers=uni.t, json={**body, "due_at": "2025-12-09T17:00"})
    await uni.mark(a)
    await uni.mark(a, marks=16)  # a correction isn't announced
    assert (await notices())[2:] == [("New due date", None), ("New due date", uni.dev.user_id), ("Assignment marked", uni.ana.user_id)]


async def test_the_next_term_can_be_prepared(client, db, uni):
    spring = await uni.added(where=uni.key(uni.physics, uni.spring), due_at="2026-03-01T12:00")
    assert await uni.mine(term_id=uni.spring.id) == {}
    assert code(await uni.hand_in(spring)) == (404, "assignment_not_found")
    assert code(await uni.mark(spring)) == (409, "term_not_started")
    assert (await db.execute(select(EnhancedNotification.id))).first() is None
    uni.clock.set(datetime(2026, 2, 16, 9, 0))
    assert set(await uni.mine()) == {spring}


async def test_a_student_who_moved_keeps_their_work(db, client, uni, factory):
    a = await uni.added()
    await uni.hand_in(a)
    await factory.insert("student_cohort_periods", {
        "student_id": uni.ana.id, "faculty_id": uni.faculty.id, "semester": 1, "start_date": date(2025, 1, 1),
        "end_date": date(2025, 12, 1), "reason": "moved"})
    await db.execute(text("UPDATE students SET semester = 2, cohort_since = '2025-12-02' WHERE id = :i"), {"i": uni.ana.id})
    await db.commit()
    db.expire_all()
    uni.clock.set(datetime(2025, 12, 5, 9, 0))
    assert (await uni.mine())[a]["submission"] and "Ana" in await uni.roster(a)
    res = await client.delete(f"/api/subjects/{uni.maths.id}", headers=uni.admin)
    assert res.status_code == 409 and "assignments" in res.text
