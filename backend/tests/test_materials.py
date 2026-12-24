"""Course materials (DOMAIN_RULES §11): who may add, change and open them, and what happens to the files."""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pytest
from sqlalchemy import select, text

from app.core.config import settings
from app.models import AuditLog
from app.services import materials

pytestmark = pytest.mark.integration

URL = "/api/materials"
IN_TERM, NEXT_TERM = datetime(2025, 12, 1, 9, 0), datetime(2026, 2, 16, 9, 0)


@pytest.fixture
async def uni(client, db, factory, frozen_now, auth_headers, tmp_path, monkeypatch):
    """Autumn (now) and spring. Ana is in semester 1, Dev in semester 2 and retakes Maths with semester 1.
    `teacher` teaches Maths in autumn and Physics in spring."""
    class U:
        pass

    u = U()
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    monkeypatch.setattr(settings, "max_file_size", 1000)
    u.folder, u.clock = Path(tmp_path), frozen_now(IN_TERM)
    u.faculty = await factory.faculty()
    u.maths, u.physics, u.chemistry = [await factory.subject(faculty=u.faculty) for _ in range(3)]
    u.ana, u.dev = [await factory.student(faculty=u.faculty, semester=s, enrolled_on=date(2025, 1, 1)) for s in (1, 2)]
    u.autumn = await factory.term(start_date="2025-09-01", end_date="2026-01-16", academic_year=2026)
    u.spring = await factory.term(start_date="2026-02-01", end_date="2026-06-15", academic_year=2026, semester_number=2)
    u.teacher, u.other = await factory.teacher(faculty=u.faculty), await factory.teacher(faculty=u.faculty)
    for subject, semester, start, teacher, term in (
        (u.maths, 1, 9, u.teacher, u.autumn), (u.physics, 1, 10, u.other, u.autumn),
        (u.chemistry, 2, 9, None, u.autumn), (u.physics, 1, 9, u.teacher, u.spring),
    ):
        await factory.class_schedule(subject=subject, faculty=u.faculty, day_of_week="MONDAY", start_time=f"{start:02}:00",
                                     end_time=f"{start:02}:45", semester=semester, term=term, teacher=teacher)
    await factory.insert("subject_retakes", {"student_id": u.dev.id, "term_id": u.autumn.id, "faculty_id": u.faculty.id,
                                             "semester": 1, "subject_id": u.maths.id})
    u.admin = auth_headers(await factory.admin())
    u.reader = auth_headers(await factory.admin(permissions=["manage_results"]))
    u.t, u.o, u.a, u.d = [auth_headers(p) for p in (u.teacher, u.other, u.ana, u.dev)]
    await db.commit()

    def key(subject=None, semester=1, term=None):
        return {"term_id": (term or u.autumn).id, "faculty_id": u.faculty.id, "semester": semester,
                "subject_id": (subject or u.maths).id}

    async def add(headers=None, *, name="Week 1.pdf", content=b"slides", url=None, title="Week 1", **where):
        data = {**key(**where), "title": title, **({"url": url} if url else {})}
        return await client.post(URL, headers=headers or u.t, data={k: str(v) for k, v in data.items()},
                                 files=None if url else {"file": (name, content)})

    async def added(*args, **kw):
        res = await add(*args, **kw)
        assert res.status_code == 200, res.text
        return res.json()["id"]

    async def mine(headers, **params):
        res = await client.get(f"{URL}/me", headers=headers, params=params)
        assert res.status_code == 200, res.text
        return {s["subject_id"]: [m["title"] for m in s["materials"]] for s in res.json()["subjects"]}

    async def open_file(material_id, headers):
        return await client.get(f"{URL}/{material_id}/file", headers=headers)

    u.key, u.add, u.added, u.mine, u.open = key, add, added, mine, open_file
    u.files = lambda: [p for p in u.folder.rglob("*") if p.is_file()]
    return u


def code(res):
    return res.status_code, res.json()["detail"]["code"]


async def test_teacher_shares_a_file_and_the_class_downloads_it(client, uni):
    material = await uni.added(name="C:\\notes\\Sáturday <1>.PDF", content=b"\x00slides")
    assert await uni.mine(uni.a) == {uni.maths.id: ["Week 1"], uni.physics.id: []}
    for headers in (uni.a, uni.d, uni.t, uni.admin, uni.reader):
        res = await uni.open(material, headers)
        assert res.status_code == 200 and res.content == b"\x00slides"
    assert res.headers["content-disposition"].startswith("attachment") and res.headers["x-content-type-options"] == "nosniff"
    assert "S%C3%A1turday%201.pdf" in res.headers["content-disposition"]
    view = (await client.get(URL, headers=uni.t, params=uni.key())).json()
    assert view["can_edit"] is True and view["materials"][0]["file_name"] == "Sáturday 1.pdf"
    assert view["materials"][0]["size_bytes"] == 7 and "stored_name" not in view["materials"][0]


async def test_only_the_class_can_open_it(client, uni):
    maths, chemistry = await uni.added(), await uni.added(uni.admin, subject=uni.chemistry, semester=2)
    assert code(await uni.open(chemistry, uni.a)) == (404, "material_not_found")
    assert code(await uni.open(maths, uni.o)) == (403, "not_your_class")
    assert (await client.get(f"{URL}/{maths}/file")).status_code in (401, 403)
    # Dev is in semester 2 and sees Maths of semester 1 as a retake, but not Physics.
    subjects = (await client.get(f"{URL}/me", headers=uni.d)).json()["subjects"]
    assert {s["subject_id"]: s["retake"] for s in subjects} == {uni.maths.id: True, uni.chemistry.id: False}


async def test_only_the_class_teachers_and_permitted_admins_change_it(client, uni):
    material = await uni.added()
    body = {"title": "New", "description": "", "url": None}
    for headers, answer in ((uni.o, "not_your_class"), (uni.reader, "permission_required")):
        assert code(await uni.add(headers)) == (403, answer)
        assert code(await client.put(f"{URL}/{material}", headers=headers, json=body)) == (403, answer)
        assert code(await client.delete(f"{URL}/{material}", headers=headers)) == (403, answer)
    assert (await client.delete(f"{URL}/{material}", headers=uni.a)).status_code == 403
    assert (await client.get(URL, headers=uni.a, params=uni.key())).status_code == 403
    assert len(uni.files()) == 1  # refused uploads leave nothing behind
    assert code(await uni.add(uni.admin, semester=5)) == (404, "class_not_found")
    assert (await client.put(f"{URL}/{material}", headers=uni.admin, json=body)).status_code == 200
    assert await uni.mine(uni.a) == {uni.maths.id: ["New"], uni.physics.id: []}


async def test_files_are_checked(uni):
    for kw, answer in (
        ({"name": "virus.exe"}, (422, "file_type_not_allowed")), ({"name": "page.html"}, (422, "file_type_not_allowed")),
        ({"name": ".pdf"}, (422, "file_type_not_allowed")), ({"content": b""}, (422, "empty_file")),
        ({"content": b"x" * 1001}, (413, "file_too_large")), ({"title": "  "}, (422, "invalid_title")),
    ):
        assert code(await uni.add(**kw)) == answer
    assert uni.files() == []


async def test_links(client, uni):
    for url in ("javascript:alert(1)", "example.com", "https://", "ftp://example.com/x", "https://a b.com"):
        assert code(await uni.add(url=url)) == (422, "invalid_link")
    link = await uni.added(url="https://example.com/video")
    assert code(await uni.open(link, uni.a)) == (409, "not_a_file")
    bad = {"title": "Video", "description": None, "url": "data:text/html,x"}
    assert code(await client.put(f"{URL}/{link}", headers=uni.t, json=bad)) == (422, "invalid_link")


async def test_deleting_removes_the_file_and_is_logged(client, db, uni):
    material = await uni.added()
    assert (await client.delete(f"{URL}/{material}", headers=uni.t)).status_code == 200
    assert uni.files() == [] and code(await uni.open(material, uni.a)) == (404, "material_not_found")
    log = (await db.execute(select(AuditLog).where(AuditLog.entity_type == "course_material").order_by(AuditLog.id))).scalars().all()
    assert [e.summary for e in log] == ["Added course material Week 1", "Deleted course material Week 1"]
    assert all("stored_name" not in e.changes for e in log)


async def test_a_lost_file_is_reported(uni):
    material = await uni.added()
    uni.files()[0].unlink()
    assert code(await uni.open(material, uni.a)) == (404, "file_missing")


async def test_the_next_term_can_be_prepared_and_the_old_one_stays_readable(client, db, uni):
    old, new = await uni.added(), await uni.added(subject=uni.physics, term=uni.spring, title="Spring")
    view = (await client.get(URL, headers=uni.t, params=uni.key(uni.physics, term=uni.spring))).json()
    assert view["visible_from"] == "2026-02-01"
    assert code(await uni.open(new, uni.a)) == (404, "material_not_found")
    assert await uni.mine(uni.a, term_id=uni.spring.id) == {}

    # Between the terms the teacher can still correct the old one.
    uni.clock.set(datetime(2026, 1, 20, 9, 0))
    assert (await client.get(URL, headers=uni.t, params=uni.key())).json()["can_edit"] is True

    uni.clock.set(NEXT_TERM)
    assert await uni.mine(uni.a) == {uni.physics.id: ["Spring"]}
    assert (await uni.mine(uni.a, term_id=uni.autumn.id))[uni.maths.id] == ["Week 1"]
    assert (await uni.open(old, uni.a)).status_code == 200
    assert code(await uni.add()) == (409, "term_closed")
    assert code(await client.delete(f"{URL}/{old}", headers=uni.t)) == (409, "term_closed")
    assert (await client.delete(f"{URL}/{old}", headers=uni.admin)).status_code == 200


async def test_a_student_keeps_the_materials_of_an_earlier_class(client, db, factory, uni):
    material = await uni.added()
    uni.clock.set(NEXT_TERM)
    await factory.insert("student_cohort_periods", {
        "student_id": uni.ana.id, "faculty_id": uni.faculty.id, "semester": 1, "start_date": date(2025, 1, 1),
        "end_date": date(2026, 1, 31), "reason": "promoted"})
    await db.execute(text("UPDATE students SET semester = 2, cohort_since = '2026-02-01' WHERE id = :i"), {"i": uni.ana.id})
    await db.commit()
    db.expire_all()
    assert (await uni.open(material, uni.a)).status_code == 200
    assert (await uni.mine(uni.a, term_id=uni.autumn.id))[uni.maths.id] == ["Week 1"]
    # A new student of semester 1 wasn't in last term's class.
    late = await factory.student(faculty=uni.faculty, semester=1, enrolled_on=date(2026, 2, 1))
    await db.commit()
    from tests.support.auth import auth_headers
    assert code(await uni.open(material, auth_headers(late))) == (404, "material_not_found")


async def test_class_list_and_limits(client, uni, monkeypatch):
    await uni.added()
    page = (await client.get(f"{URL}/classes", headers=uni.t)).json()
    assert page["term_id"] == uni.autumn.id and [t["id"] for t in page["terms"]] == [uni.spring.id, uni.autumn.id]
    assert [(c["subject_id"], c["materials"]) for c in page["classes"]] == [(uni.maths.id, 1)]
    everything = (await client.get(f"{URL}/classes", headers=uni.reader, params={"limit": 2})).json()
    assert everything["total"] == 3 and len(everything["classes"]) == 2
    monkeypatch.setattr(materials, "MAX_PER_CLASS", 1)
    assert code(await uni.add()) == (409, "too_many_materials")


async def test_a_subject_with_materials_is_not_deleted(client, uni):
    await uni.added()
    res = await client.delete(f"/api/subjects/{uni.maths.id}", headers=uni.admin)
    assert res.status_code == 409 and "course_materials" in res.text
