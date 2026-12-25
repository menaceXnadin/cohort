"""Admissions (DOMAIN_RULES §15): applying without an account, deciding, and becoming a student."""
from __future__ import annotations

import io
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import func, select, text

from app.core.config import settings
from app.models import AdmissionPlace, Application, AuditLog, PublicRequest, Student, User
from app.services import admissions
from app.services.student_photos import image_of
from tests.support.fake_face import unit_embedding

pytestmark = pytest.mark.integration

NOW = datetime(2027, 5, 10, 9, 0)
PDF = b"%PDF-1.7 marks"
MAYA = {"full_name": "Maya  Rai", "email": "Maya@Example.com", "phone_number": "9800000001", "date_of_birth": "2008-04-02",
        "address": "Lalitpur", "guardian_name": "Sita Rai", "guardian_phone": "9800000002", "school": "Hill School",
        "qualification": "+2 Science", "grade": "3.6 GPA", "completed_year": 2027, "agreed": True}


def jpeg() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (640, 480), (120, 90, 80)).save(out, "JPEG")
    return out.getvalue()


def _code(res):
    return res.status_code, res.json()["detail"]["code"]


@pytest.fixture
async def uni(client, db, factory, frozen_now, auth_headers, tmp_path, monkeypatch, fake_face):
    class U:
        pass

    u = U()
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    u.folder, u.clock = Path(tmp_path), frozen_now(NOW)
    fake_face.set_face(unit_embedding(1))
    u.faculty, u.other = await factory.faculty(name="Science"), await factory.faculty(name="Law")
    u.office = auth_headers(await factory.admin(permissions=["manage_admissions"]))
    u.student = await factory.student(faculty=u.faculty)
    u.reader = auth_headers(await factory.admin(permissions=["manage_students", "manage_admins"]))
    await db.commit()

    async def send(method, path, body=None, headers=None):
        return await client.request(method, f"/api/admissions{path}", json=body, headers=headers or u.office)

    def round_body(seats=1, **over):
        return {"name": "Autumn 2027", "opens_on": "2027-05-01", "closes_on": "2027-06-30", "starts_on": "2027-09-01",
                "instructions": "Bring the originals.", "faculties": [{"faculty_id": u.faculty.id, "seats": seats}], **over}

    async def apply(files=(("marks.pdf", PDF),), photo=None, **over):
        body = {"round_id": u.round, "faculty_id": u.faculty.id, **MAYA, **over}
        return await client.post("/api/admissions/apply", data={"application": json.dumps(body)},
                                 files=[("photo", ("me.jpg", photo or jpeg())), *(("files", f) for f in files)])

    async def applied(**over):
        """``(id, reference)`` of a new application."""
        res = await apply(**over)
        assert res.status_code == 200, res.text
        reference = res.json()["reference"]
        return (await db.execute(select(Application.id).where(Application.reference == reference))).scalar_one(), reference

    async def decide(a, decision="accepted", **body):
        return await send("POST", f"/applications/{a}/decision", {"decision": decision, **body})

    u.send, u.round_body, u.apply, u.applied, u.decide = send, round_body, apply, applied, decide
    u.round = (await send("POST", "/rounds", round_body())).json()["id"]
    u.stored = lambda: [p for p in u.folder.rglob("*") if p.is_file()]
    return u


async def test_from_application_to_student(uni, client, db):
    u = uni
    [offered] = (await client.get("/api/admissions/open")).json()["rounds"]
    assert offered["name"] == "Autumn 2027" and offered["faculties"] == [{"id": u.faculty.id, "name": "Science"}]
    a, reference = await u.applied()
    own = {"reference": reference.lower().replace("-", " "), "email": "MAYA@example.com"}
    seen = (await client.post("/api/admissions/status", json=own)).json()
    assert (seen["status"], seen["full_name"], seen["faculty_name"], seen["can_withdraw"]) == ("submitted", "Maya Rai", "Science", True)

    [listed] = (await u.send("GET", f"/applications?round_id={u.round}&status=submitted&search=maya")).json()["applications"]
    assert (listed["id"], listed["email"]) == (a, "maya@example.com")
    detail = (await u.send("GET", f"/applications/{a}")).json()
    assert (detail["school"], detail["seats"], detail["taken"], detail["email_in_use"]) == ("Hill School", 1, 0, False)
    assert (await u.send("GET", f"/applications/{a}/photo")).content[:2] == b"\xff\xd8"
    file = await u.send("GET", f"/files/{detail['files'][0]['id']}")
    assert file.content == PDF and "attachment" in file.headers["content-disposition"]

    assert _code(await u.send("POST", f"/applications/{a}/enroll")) == (409, "not_accepted")
    assert (await u.decide(a, note="Welcome")).json()["status"] == "accepted"
    made = (await u.send("POST", f"/applications/{a}/enroll")).json()
    student = await db.get(Student, made["student_id"])
    assert (student.name, student.semester, student.batch, student.enrolled_on, student.faculty_id, student.phone_number, student.emergency_contact) == (
        "Maya Rai", 1, 2027, date(2027, 9, 1), u.faculty.id, "9800000001", "9800000002")
    assert await image_of(db, student.id)
    seen = (await client.post("/api/admissions/status", json=own)).json()
    assert (seen["status"], seen["note"], seen["student_number"], seen["can_withdraw"]) == ("enrolled", "Welcome", student.student_id, False)
    reset = await client.post("/api/auth/reset-password", json={"token": made["setup_url"].split("token=")[1], "new_password": "a-new-password-1"})
    assert reset.status_code == 200
    signed_in = await client.post("/api/auth/login", json={"email": "maya@example.com", "password": "a-new-password-1"})
    assert signed_in.status_code == 200

    assert _code(await u.send("POST", f"/applications/{a}/enroll")) == (409, "not_accepted")
    assert _code(await u.decide(a, "rejected", note="No")) == (409, "not_open")
    log = (await db.execute(select(AuditLog.summary, AuditLog.changes).where(AuditLog.entity_type == "application").order_by(AuditLog.id))).all()
    assert {s for s, _ in log} == {f"Changed application of Maya Rai ({reference})"}
    assert [c["status"] for _, c in log] == [{"old": "submitted", "new": "accepted"}, {"old": "accepted", "new": "enrolled"}]


async def test_what_an_application_needs(uni, db, fake_face):
    u = uni
    for over in ({"agreed": False}, {"email": "maya"}, {"phone_number": "call me"}, {"full_name": " "}):
        assert (await u.apply(**over)).status_code == 422
    assert _code(await u.apply(date_of_birth="2020-01-01")) == (422, "invalid_date_of_birth")
    assert _code(await u.apply(files=())) == (422, "files_required")
    assert _code(await u.apply(files=[(f"{i}.pdf", PDF) for i in range(admissions.MAX_FILES + 1)])) == (422, "too_many_files")
    assert _code(await u.apply(files=[("marks.html", b"<script>")])) == (422, "file_type_not_allowed")
    assert _code(await u.apply(files=[("marks.pdf", b"<script>")])) == (422, "file_unreadable")
    assert _code(await u.apply(files=[("marks.pdf", PDF + b"0" * admissions.MAX_FILE_SIZE)])) == (413, "file_too_large")
    assert _code(await u.apply(photo=b"not a picture")) == (422, "photo_unreadable")
    fake_face.set_no_face()
    assert _code(await u.apply()) == (422, "photo_unclear")
    fake_face.set_face(unit_embedding(1))
    assert _code(await u.apply(faculty_id=u.other.id)) == (409, "applications_closed")
    await u.applied()
    assert _code(await u.apply(email="maya@example.com")) == (409, "already_applied")
    assert (await db.execute(select(func.count(Application.id)))).scalar_one() == 1
    assert len(u.stored()) == 1  # nothing is left of the refused ones


async def test_only_while_the_round_is_open(uni, client):
    u = uni
    u.clock.set(datetime(2027, 6, 30, 23, 30))
    await u.applied()
    u.clock.set(datetime(2027, 7, 1, 0, 5))
    assert _code(await u.apply(email="late@example.com")) == (409, "applications_closed")
    assert (await client.get("/api/admissions/open")).json()["rounds"] == []
    u.clock.set(datetime(2027, 4, 30, 9, 0))
    assert (await client.get("/api/admissions/open")).json()["next"] == {"name": "Autumn 2027", "opens_on": "2027-05-01"}


async def test_requests_of_one_address_are_limited(uni, client, db, monkeypatch):
    u = uni
    monkeypatch.setattr(admissions, "LIMITS", {"apply": 2, "status": 2})
    _, reference = await u.applied()
    assert (await u.apply(agreed=False)).status_code == 422
    assert _code(await u.apply(email="next@example.com")) == (429, "too_many_requests")
    own = {"reference": reference, "email": "maya@example.com"}
    for _ in range(3):  # finding your own doesn't count
        assert (await client.post("/api/admissions/status", json=own)).status_code == 200
    for wrong in ({**own, "email": "bo@example.com"}, {**own, "reference": "AAAAA-AAAAA"}):
        assert _code(await client.post("/api/admissions/status", json=wrong)) == (404, "application_not_found")
    assert _code(await client.post("/api/admissions/withdraw", json=own)) == (429, "too_many_requests")
    await db.execute(text("UPDATE public_requests SET created_at = created_at - interval '2 days'"))
    await admissions.purge(db)
    assert (await db.execute(select(func.count(PublicRequest.id)))).scalar_one() == 0


async def test_withdrawing_and_applying_again(uni, client, db):
    u = uni
    a, reference = await u.applied()
    own = {"reference": reference, "email": "maya@example.com"}
    await u.decide(a)
    assert (await client.post("/api/admissions/withdraw", json=own)).status_code == 200
    assert _code(await client.post("/api/admissions/withdraw", json=own)) == (409, "cannot_withdraw")
    assert _code(await u.decide(a)) == (409, "not_open")
    b, _ = await u.applied()
    assert (await u.decide(b)).status_code == 200  # the seat is free again
    actor = (await db.execute(select(AuditLog.actor_name).where(AuditLog.entity_type == "application").order_by(AuditLog.id))).scalars().all()
    assert actor[1] == "Applicant"


async def test_seats_and_changed_decisions(uni):
    u = uni
    a, _ = await u.applied()
    b, _ = await u.applied(email="bo@example.com")
    assert (await u.decide(a)).status_code == 200
    full = await u.decide(b)
    assert _code(full) == (409, "no_seats_left") and full.json()["detail"]["details"] == {"seats": 1, "taken": 1}
    assert (await u.decide(a, note="See you")).status_code == 200  # already has its seat
    assert (await u.decide(b, "waitlisted")).status_code == 200
    assert _code(await u.decide(a, "rejected")) == (422, "note_required")
    assert (await u.decide(a, "rejected", note="Papers missing")).status_code == 200
    assert (await u.decide(b)).status_code == 200
    assert (await u.decide(a, over_seats=True)).status_code == 200
    [row] = (await u.send("GET", "/rounds")).json()["rounds"]
    assert row["state"] == "open" and row["counts"]["accepted"] == 2 and row["faculties"][0]["taken"] == 2


async def test_an_email_that_already_has_an_account(uni, db):
    u = uni
    email = (await db.execute(select(User.email).where(User.id == u.student.user_id))).scalar_one()
    a, _ = await u.applied(email=email)
    assert (await u.send("GET", f"/applications/{a}")).json()["email_in_use"] is True
    await u.decide(a)
    assert _code(await u.send("POST", f"/applications/{a}/enroll")) == (409, "email_in_use")


async def test_rounds(uni, db):
    u = uni
    assert _code(await u.send("POST", "/rounds", u.round_body(name="autumn 2027"))) == (409, "round_exists")
    assert _code(await u.send("POST", "/rounds", u.round_body(name="B", closes_on="2027-04-01"))) == (422, "invalid_dates")
    assert _code(await u.send("POST", "/rounds", u.round_body(name="B", faculties=[{"faculty_id": 10**8}]))) == (422, "unknown_faculty")
    both = u.round_body(faculties=[{"faculty_id": u.faculty.id, "seats": 5}, {"faculty_id": u.other.id}])
    assert (await u.send("PUT", f"/rounds/{u.round}", both)).status_code == 200
    places = select(AdmissionPlace.faculty_id, AdmissionPlace.seats).where(AdmissionPlace.round_id == u.round)
    assert set((await db.execute(places)).tuples()) == {(u.faculty.id, 5), (u.other.id, None)}
    await u.applied()
    only_law = u.round_body(faculties=[{"faculty_id": u.other.id}])
    assert _code(await u.send("PUT", f"/rounds/{u.round}", only_law)) == (409, "faculty_has_applications")
    assert _code(await u.send("DELETE", f"/rounds/{u.round}")) == (409, "round_has_applications")
    assert (await u.send("PUT", f"/rounds/{u.round}", u.round_body())).status_code == 200
    assert (await db.execute(places)).tuples().all() == [(u.faculty.id, 1)]
    spare = (await u.send("POST", "/rounds", u.round_body(name="Spare"))).json()["id"]
    assert (await u.send("DELETE", f"/rounds/{spare}")).status_code == 200


async def test_applications_are_only_for_those_allowed(uni, auth_headers):
    u = uni
    a, _ = await u.applied()
    file = (await u.send("GET", f"/applications/{a}")).json()["files"][0]["id"]
    for headers in (u.reader, auth_headers(u.student)):
        for path in ("/rounds", f"/applications?round_id={u.round}", f"/applications/{a}", f"/applications/{a}/photo", f"/files/{file}"):
            assert (await u.send("GET", path, headers=headers)).status_code == 403, path


async def test_new_students_are_not_promoted_before_they_start(uni, client, factory, auth_headers):
    u = uni
    a, _ = await u.applied()
    await u.decide(a)
    await u.send("POST", f"/applications/{a}/enroll")
    office = auth_headers(await factory.admin(permissions=["manage_students"]))
    url = f"/api/promotions/{u.faculty.id}"
    before = (await client.get(url, headers=office)).json()["total_students"]
    u.clock.set(datetime(2027, 9, 1) + timedelta(hours=9))
    assert (await client.get(url, headers=office)).json()["total_students"] == before + 1
