"""The office's photo of a student (docs/system/face-verification.md §8b): compulsory for a new
student, who may see it, and face registration must match it."""
from __future__ import annotations

import base64
import io
from datetime import datetime
import json
from types import SimpleNamespace

import pytest
from PIL import Image
from sqlalchemy import text

from tests.support.fake_face import enrolment_burst, face_spec, frontal, turned, unit_embedding
from tests.test_face_enrollment import enrol, events, new_challenge, set_face_policy

pytestmark = pytest.mark.integration

STATUS = "/api/face-recognition/enrollment"
ME, FRIEND = unit_embedding(10), unit_embedding(20)


def picture(size=(1200, 900), fmt="PNG") -> str:
    out = io.BytesIO()
    Image.new("RGB", size, (120, 90, 80)).save(out, fmt)
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


def new_student(faculty, **over) -> dict:
    return {"user": {"email": "new@example.com", "password": "Passw0rd1", "full_name": "New Student"}, "student_id": "NEW-1",
            "faculty_id": faculty.id, "semester": 1, "year": 1, "batch": 2025, "photo": picture(), **over}


@pytest.fixture
async def world(db, factory, auth_headers):
    faculty = await factory.faculty()
    student, classmate = await factory.student(faculty=faculty, student_id="STU-1"), await factory.student(faculty=faculty)
    teacher, stranger = await factory.teacher(faculty=faculty), await factory.teacher()
    admin = await factory.admin()
    await db.commit()
    return SimpleNamespace(faculty=faculty, student=student, classmate=classmate, admin=auth_headers(admin),
                           admin_id=admin.user_id, teacher=auth_headers(teacher), stranger=auth_headers(stranger),
                           me=auth_headers(student), other=auth_headers(classmate))


async def count(db, table) -> int:
    return (await db.execute(text(f"SELECT count(*) FROM {table}"))).scalar()


def code(res) -> str:
    return res.json()["detail"]["code"]


async def test_a_new_student_needs_a_clear_photo(client, db, world, fake_face):
    before = await count(db, "students")
    for photo in (None, "", "  "):
        res = await client.post("/api/students/", headers=world.admin, json=new_student(world.faculty, photo=photo))
        assert (res.status_code, code(res)) == (422, "photo_required")
    res = await client.post("/api/students/", headers=world.admin, json=new_student(world.faculty, photo="bm90IGEgcGljdHVyZQ=="))
    assert (res.status_code, code(res)) == (422, "photo_unreadable")
    fake_face.set_frames([frontal(ME, sharpness=1.0)])
    res = await client.post("/api/students/", headers=world.admin, json=new_student(world.faculty))
    assert (res.status_code, code(res)) == (422, "photo_unclear")
    assert await count(db, "students") == before and await count(db, "student_photos") == 0

    fake_face.set_frames([frontal(ME)])
    res = await client.post("/api/students/", headers=world.admin, json=new_student(world.faculty))
    assert res.status_code == 200, res.text
    row = (await db.execute(text("SELECT p.image, p.uploaded_by, s.photo_at FROM student_photos p JOIN students s "
                                 "ON s.id = p.student_id WHERE s.student_id = 'NEW-1'"))).one()
    saved = Image.open(io.BytesIO(row.image))
    assert saved.format == "JPEG" and max(saved.size) == 800
    assert row.uploaded_by == world.admin_id and row.photo_at is not None


@pytest.mark.parametrize("spec, issue", [
    (dict(error="no_face"), "no_face"),
    (dict(sharpness=1.0), "too_blurry"),
    (dict(brightness=10), "too_dark"),
    (dict(yaw=0.4), "not_frontal"),
    (dict(faces_detected=2, secondary_face_ratio=0.6), "multiple_faces"),
])
async def test_checking_a_photo_says_what_is_wrong(client, world, fake_face, spec, issue):
    fake_face.set_frames([face_spec(ME, **spec)])
    res = await client.post("/api/students/photos/check", headers=world.admin, json={"photo": picture()})
    assert (res.status_code, code(res)) == (422, "photo_unclear")
    assert issue in res.json()["detail"]["details"]["issues"]


async def test_checking_a_good_photo_saves_nothing(client, db, world, fake_face):
    fake_face.set_frames([frontal(ME)])
    res = await client.post("/api/students/photos/check", headers=world.admin, json={"photo": picture()})
    assert res.status_code == 200 and await count(db, "student_photos") == 0


async def test_who_may_add_and_see_a_photo(client, world, fake_face):
    fake_face.set_frames([frontal(ME)])
    url = f"/api/students/{world.student.id}/photo"
    assert code(await client.get(url, headers=world.admin)) == "no_photo"
    for who in (world.me, world.teacher):
        assert (await client.put(url, headers=who, json={"photo": picture()})).status_code == 403
        assert (await client.post("/api/students/photos", headers=who, json={"student_id": "STU-1", "photo": picture()})).status_code == 403
        assert (await client.post("/api/students/photos/check", headers=who, json={"photo": picture()})).status_code == 403
    res = await client.put(url, headers=world.admin, json={"photo": picture()})
    assert res.status_code == 200 and res.json()["matches_registered_face"] is None
    for who, expected in ((world.admin, 200), (world.me, 200), (world.other, 403), (world.stranger, 403)):
        assert (await client.get(url, headers=who)).status_code == expected
    res = await client.get(url, headers=world.me)
    assert res.headers["content-type"] == "image/jpeg" and "no-store" in res.headers["cache-control"]


async def test_photos_can_be_added_by_student_id(client, world, fake_face):
    fake_face.set_frames([frontal(ME)])
    summary = (await client.get("/api/students/summary", headers=world.admin)).json()
    assert summary["without_photo"] == 2
    res = await client.post("/api/students/photos", headers=world.admin, json={"student_id": " stu-1 ", "photo": picture()})
    assert res.status_code == 200 and res.json()["id"] == world.student.id
    res = await client.post("/api/students/photos", headers=world.admin, json={"student_id": "NOBODY", "photo": picture()})
    assert (res.status_code, code(res)) == (404, "student_not_found")
    assert (await client.get("/api/students/summary", headers=world.admin)).json()["without_photo"] == 1
    listed = (await client.get("/api/students/list", params={"without_photo": True}, headers=world.admin)).json()
    assert [s["id"] for s in listed["items"]] == [world.classmate.id]


async def test_face_registration_needs_the_photo_first(client, db, world, auth_headers, fake_face):
    status = (await client.get(STATUS, headers=world.me)).json()
    assert status["photo_missing"] is True and status["can_enroll"] is False and "office" in status["message"]
    fake_face.set_frames(enrolment_burst(ME))
    res = await enrol(client, auth_headers, world.student, challenge=await new_challenge(db, world.student))
    assert (res.status_code, code(res)) == (409, "photo_required")

    await set_face_policy(db, require_photo_match=False)
    assert (await client.get(STATUS, headers=world.me)).json()["can_enroll"] is True
    res = await enrol(client, auth_headers, world.student, challenge=await new_challenge(db, world.student))
    assert res.status_code == 200, res.text


@pytest.mark.parametrize("frames", [
    [frontal(FRIEND), turned(FRIEND, "left"), turned(FRIEND, "right")],
    [frontal(ME), turned(FRIEND, "left"), turned(ME, "right")],  # a friend turns the head
])
async def test_another_person_cannot_register(client, db, factory, world, auth_headers, fake_face, frames):
    await factory.student_photo(world.student)
    await db.commit()
    fake_face.set_frames([*frames, frontal(ME)])  # the last one is the office's photo
    res = await enrol(client, auth_headers, world.student, challenge=await new_challenge(db, world.student))
    assert (res.status_code, code(res)) == (422, "photo_mismatch")
    assert "similarity" not in json.dumps(res.json()["detail"])
    stored = (await db.execute(text("SELECT face_encoding IS NULL FROM students WHERE id = :i"), {"i": world.student.id})).scalar()
    assert stored
    assert [e["action"] for e in await events(db, world.student.id)] == ["photo_blocked"]


async def test_the_right_person_registers_and_a_new_photo_is_compared(client, db, factory, world, auth_headers, fake_face):
    await factory.student_photo(world.student)
    await db.commit()
    fake_face.set_frames([*enrolment_burst(ME), frontal(ME)])
    res = await enrol(client, auth_headers, world.student, challenge=await new_challenge(db, world.student))
    assert res.status_code == 200, res.text
    for face, expected in ((ME, True), (FRIEND, False)):
        fake_face.set_frames([frontal(face)])
        res = await client.put(f"/api/students/{world.student.id}/photo", headers=world.admin, json={"photo": picture()})
        assert res.json()["matches_registered_face"] is expected
    assert (await client.get(f"/api/students/{world.student.id}/face", headers=world.admin)).json()["photo_at"]


async def test_a_new_student_without_an_id_gets_the_next_number(client, db, factory, world, fake_face, frozen_now):
    frozen_now(datetime(2026, 9, 1, 10))
    law = await factory.faculty(name="Law", code="LAWS")
    for number in ("LAWS2026999", "LAWS20261000", "LAWS20261001", "LAWS2025007"):
        await factory.student(faculty=law, student_id=number)
    await db.commit()
    fake_face.set_frames([frontal(ME)])
    res = await client.post("/api/students/", headers=world.admin, json=new_student(law, student_id=""))
    assert (res.status_code, res.json().get("student_id")) == (200, "LAWS20261002")

    unknown = new_student(SimpleNamespace(id=999999), student_id="")
    assert (await client.post("/api/students/", headers=world.admin, json=unknown)).status_code == 400
