"""The change log records who changed what, without anyone having to remember to call it
(docs/system/architecture.md, "Change log")."""
from datetime import datetime, timezone

from sqlalchemy import select

from app.models import AuditLog, Student, User
from app.services import audit_log

URL = "/api/audit-log"


async def _log(db, **filters):
    query = select(AuditLog).order_by(AuditLog.id)
    for name, value in filters.items():
        query = query.where(getattr(AuditLog, name) == value)
    return list((await db.execute(query)).scalars())


async def test_update_records_actor_old_and_new_values(client, db, factory, auth_headers):
    admin = await factory.admin(full_name="Asha Admin")
    student = await factory.student(semester=2)

    res = await client.put(f"/api/students/{student.id}", headers=auth_headers(admin), json={"semester": 3})
    assert res.status_code == 200, res.text

    [entry] = await _log(db, entity_type="student", entity_id=student.id)
    assert (entry.actor_user_id, entry.actor_name, entry.actor_role) == (admin.user.id, "Asha Admin", "admin")
    assert entry.action == "updated"
    assert entry.changes["semester"] == {"old": 2, "new": 3}
    assert student.name in entry.summary

    # Saving the same values again is not a change.
    await client.put(f"/api/students/{student.id}", headers=auth_headers(admin), json={"semester": 3})
    assert len(await _log(db, entity_type="student", entity_id=student.id)) == 1


async def test_deactivation_has_its_own_action(client, db, factory, auth_headers):
    admin, student = await factory.admin(), await factory.student()
    assert (await client.delete(f"/api/students/{student.id}", headers=auth_headers(admin))).status_code == 200
    [entry] = await _log(db, entity_type="user", entity_id=student.user.id)
    assert (entry.action, entry.changes) == ("deactivated", {"is_active": {"old": True, "new": False}})


async def test_hard_delete_keeps_the_values_that_were_deleted(client, db, factory, auth_headers):
    admin, student = await factory.admin(), await factory.student()
    res = await client.delete(f"/api/students/{student.id}?hard=true", headers=auth_headers(admin))
    assert res.status_code == 200 and res.json()["deleted"]
    [profile] = await _log(db, entity_type="student", entity_id=student.id)
    [account] = await _log(db, entity_type="user", entity_id=student.user.id)
    assert profile.action == account.action == "deleted"
    assert profile.changes["student_id"] == {"old": student.student_id}
    assert account.changes["email"] == {"old": student.user.email}
    assert "hashed_password" not in account.changes


async def test_refused_delete_leaves_no_entry(client, db, factory, auth_headers):
    admin, student = await factory.admin(), await factory.student()
    subject = await factory.subject()
    await factory.insert("marks", {"student_id": student.id, "subject_id": subject.id, "exam_type": "final",
                                   "marks_obtained": 40, "total_marks": 50,
                                   "exam_date": datetime(2026, 1, 1, tzinfo=timezone.utc)})
    res = await client.delete(f"/api/students/{student.id}?hard=true", headers=auth_headers(admin))
    assert res.status_code == 409
    assert await _log(db, action="deleted") == []


async def test_faculty_delete_logs_its_subjects_too(client, db, factory, auth_headers):
    admin, faculty = await factory.admin(), await factory.faculty()
    subject = await factory.subject(faculty=faculty)
    res = await client.delete(f"/api/faculties/{faculty.id}?force=true", headers=auth_headers(admin))
    assert res.status_code == 200, res.text
    assert {(e.entity_type, e.entity_id) for e in await _log(db, action="deleted")} == {
        ("faculty", faculty.id), ("subject", subject.id)}


async def test_passwords_and_face_data_never_reach_the_log(client, db, factory, auth_headers, default_password):
    admin, student = await factory.admin(), await factory.student()
    link = (await client.post("/api/auth/admin/generate-reset-link", headers=auth_headers(admin),
                              json={"email": student.user.email})).json()
    res = await client.post("/api/auth/reset-password",
                            json={"token": link["reset_token"], "new_password": "a-brand-new-password"})
    assert res.status_code == 200, res.text

    issued, changed = await _log(db, entity_type="user", entity_id=student.user.id)
    assert (issued.action, issued.actor_user_id, issued.changes) == ("reset_link_issued", admin.user.id, None)
    # The reset itself is the owner's doing, not the admin's.
    assert (changed.action, changed.actor_user_id, changed.changes) == ("password_changed", student.user.id, None)

    row = await db.get(Student, student.id)
    row.face_encoding = [0.1, 0.2]
    await db.flush()
    assert await _log(db, entity_type="student") == []

    user = await db.get(User, student.user.id)
    user.hashed_password, user.full_name = "secret-hash", "New Name"
    await db.flush()
    both = (await _log(db, entity_type="user", entity_id=student.user.id))[-1]
    assert both.changes["password"] == {"new": "changed"}
    assert "secret-hash" not in str(both.changes) + both.summary


async def test_changes_without_a_signed_in_user_are_the_systems(db, factory):
    student = await factory.student()
    row = await db.get(Student, student.id)
    row.semester = 5
    await db.flush()
    [entry] = await _log(db, entity_type="student")
    assert (entry.actor_user_id, entry.actor_name) == (None, audit_log.SYSTEM)


async def test_list_filters_pages_and_names(client, db, factory, auth_headers):
    admin = await factory.admin()
    headers = auth_headers(admin)
    old, new = await factory.faculty(name="Old Faculty"), await factory.faculty(name="New Faculty")
    student = await factory.student(faculty=old)
    for body in ({"semester": 2}, {"semester": 3}, {"faculty_id": new.id}):
        assert (await client.put(f"/api/students/{student.id}", headers=headers, json=body)).status_code == 200

    only = {"entity_type": "student", "entity_id": student.id, "limit": 2}
    first = (await client.get(URL, headers=headers, params=only)).json()
    assert len(first["items"]) == 2 and first["next_before_id"] == first["items"][-1]["id"]
    assert first["items"][0]["changes"]["faculty_id"] == {"old": old.id, "new": new.id}
    assert first["names"]["faculty_id"] == {str(old.id): "Old Faculty", str(new.id): "New Faculty"}
    second = (await client.get(URL, headers=headers,
                               params={**only, "before_id": first["next_before_id"]})).json()
    assert len(second["items"]) == 1 and second["next_before_id"] is None

    async def count(**params):
        res = await client.get(URL, headers=headers, params={"entity_type": "student", **params})
        assert res.status_code == 200, res.text
        return len(res.json()["items"])

    assert await count(q=student.student_id.lower()) == 3
    assert await count(q="100%") == 0
    assert await count(actor_user_id=student.user.id) == 0
    assert await count(action="deleted") == 0
    assert await count(to="2000-01-01") == 0
    assert await count(**{"from": "2000-01-01"}) == 3
    assert (await client.get(URL, headers=headers, params={"entity_type": "nope"})).status_code == 422
    assert (await client.get(URL, headers=headers, params={"limit": 1000})).status_code == 422


async def test_only_admins_can_read_it(client, factory, auth_headers):
    for person in (await factory.student(), await factory.teacher()):
        assert (await client.get(URL, headers=auth_headers(person))).status_code == 403
