"""Who may read what: personal data, system internals, class messages and staff notes."""
from datetime import timedelta

import pytest
from sqlalchemy import text

from app.core.clock import app_today


@pytest.fixture
async def school(factory):
    """A teacher with one cohort (faculty A, semester 1), one student there and two outside it."""
    class School:
        pass

    s = School()
    s.admin = await factory.admin()
    s.faculty, s.other_faculty = await factory.faculty(), await factory.faculty()
    s.teacher = await factory.teacher(faculty=s.faculty)
    s.subject = await factory.subject(faculty=s.faculty)
    term = await factory.term(start_date=app_today() - timedelta(days=30), end_date=app_today() + timedelta(days=60))
    await factory.class_schedule(subject=s.subject, faculty=s.faculty, semester=1, teacher=s.teacher, term=term)
    s.student = await factory.student(faculty=s.faculty, semester=1)
    s.other_semester = await factory.student(faculty=s.faculty, semester=2)
    s.outsider = await factory.student(faculty=s.other_faculty, semester=1)
    return s


ADMIN_ONLY = ["/api/analytics/top-performers", "/api/system/health", "/api/realtime/metrics",
              "/api/system-settings/settings", "/api/system-settings/settings/attendance_policy"]
STAFF_ONLY = ["/api/analytics/class-averages", "/api/analytics/weekly-breakdown", "/api/analytics/subject-wise",
              "/api/analytics/insights", "/api/analytics/dashboard-summary", "/api/sidebar/stats"]


@pytest.mark.parametrize("path", ADMIN_ONLY + STAFF_ONLY)
async def test_students_cannot_read_school_wide_data(client, school, auth_headers, path):
    assert (await client.get(path, headers=auth_headers(school.student))).status_code == 403


@pytest.mark.parametrize("path", ADMIN_ONLY)
async def test_teachers_cannot_read_admin_data(client, school, auth_headers, path):
    assert (await client.get(path, headers=auth_headers(school.teacher))).status_code == 403


async def test_top_performers_limit_is_capped(client, school, auth_headers):
    res = await client.get("/api/analytics/top-performers?limit=1000000", headers=auth_headers(school.admin))
    assert res.status_code == 422


async def test_teacher_reads_only_students_they_teach(client, school, auth_headers):
    h = auth_headers(school.teacher)
    listed = await client.get("/api/students/", headers=h)
    assert [s["id"] for s in listed.json()] == [school.student.id]
    assert (await client.get(f"/api/students/{school.student.id}", headers=h)).status_code == 200
    for hidden in (school.other_semester, school.outsider):
        assert (await client.get(f"/api/students/{hidden.id}", headers=h)).status_code == 403


async def test_teacher_without_classes_sees_no_students(client, school, factory, auth_headers):
    res = await client.get("/api/students/", headers=auth_headers(await factory.teacher()))
    assert (res.status_code, res.json()) == (200, [])


async def test_unknown_role_gets_nothing():
    """A role added later must be denied until someone grants it access."""
    from types import SimpleNamespace

    from fastapi import HTTPException

    from app.api.routes.students import get_all_students

    with pytest.raises(HTTPException) as err:
        await get_all_students(skip=0, limit=10, current_user=SimpleNamespace(id=1, role="librarian"), db=None)
    assert err.value.status_code == 403


async def test_teacher_phone_numbers_are_for_admins_and_the_teacher(client, db, school, auth_headers):
    await db.execute(text("UPDATE teachers SET phone_number = '9800000000' WHERE id = :i"), {"i": school.teacher.id})
    url = f"/api/teachers/{school.teacher.id}"
    phone = {who: (await client.get(url, headers=auth_headers(getattr(school, who)))).json()["phone_number"]
             for who in ("student", "teacher", "admin")}
    assert phone == {"student": None, "teacher": "9800000000", "admin": "9800000000"}
    listed = (await client.get("/api/teachers/", headers=auth_headers(school.student))).json()
    assert [t["phone_number"] for t in listed if t["id"] == school.teacher.id] == [None]


async def test_teacher_cannot_move_themselves_to_another_faculty(client, db, school, auth_headers):
    res = await client.put("/api/teachers/me", headers=auth_headers(school.teacher), json={
        "faculty_id": school.other_faculty.id, "name": "Someone Else", "phone_number": "9811111111"})
    assert res.status_code == 200, res.text
    row = (await db.execute(text("SELECT faculty_id, name, phone_number FROM teachers WHERE id = :i"),
                            {"i": school.teacher.id})).one()
    assert (row.faculty_id, row.phone_number) == (school.faculty.id, "9811111111")
    assert row.name != "Someone Else"


async def test_create_and_list_admins(client, school, auth_headers):
    h = auth_headers(school.admin)
    res = await client.post("/api/admins/", headers=h, json={
        "admin_id": "ADM-NEW", "name": "New Admin",
        "user": {"email": "new.admin@example.com", "full_name": "New Admin", "password": "long-enough-1"}})
    assert res.status_code == 200, res.text
    assert "manage_students" in res.json()["permissions"]
    listed = await client.get("/api/admins/", headers=h)
    assert listed.status_code == 200 and "ADM-NEW" in [a["admin_id"] for a in listed.json()]


async def test_student_update_rejects_an_invalid_email(client, school, auth_headers):
    res = await client.put(f"/api/students/{school.student.id}", headers=auth_headers(school.admin), json={"email": "not-an-email"})
    assert res.status_code == 400


async def test_errors_do_not_expose_sql(client, school, auth_headers):
    res = await client.put(f"/api/students/{school.student.id}", headers=auth_headers(school.student),
                           json={"phone_number": "9" * 300})
    assert (res.status_code, res.json()["detail"]) == (500, "Failed to update student")


async def test_system_health_reports_real_services_and_sessions(client, school, auth_headers, default_password):
    await client.post("/api/auth/login", json={"email": school.student.user.email, "password": default_password})
    h = auth_headers(school.admin)
    health = (await client.get("/api/system/health", headers=h)).json()
    assert health["status"] == "healthy"
    assert health["services"]["attendance_system"] == "active"
    assert health["services"]["notification_system"] == "running"
    assert health["api"]["active_sessions"] == 1
    assert (await client.get("/api/realtime/metrics", headers=h)).json()["active_users"] == 1


# ---------------------------------------------------------------- notifications

async def _titles(client, headers):
    res = await client.get("/api/notifications/inbox", headers=headers)
    assert res.status_code == 200, res.text
    return [n["title"] for n in res.json()]


async def test_class_message_reaches_only_that_class(client, school, auth_headers):
    res = await client.post("/api/teacher/notifications/send", headers=auth_headers(school.teacher), json={
        "subject_id": school.subject.id, "semester": 1, "title": "Quiz", "message": "Tomorrow",
        "type": "info", "priority": "medium"})
    assert res.status_code == 200 and res.json()["recipients_count"] == 1, res.text
    note = res.json()["notification_id"]

    assert await _titles(client, auth_headers(school.student)) == ["Quiz"]
    for outside in (school.other_semester, school.outsider):
        h = auth_headers(outside)
        assert await _titles(client, h) == []
        assert (await client.get("/api/notifications/", headers=h)).json() == []
        assert (await client.post(f"/api/notifications/{note}/mark-read", headers=h)).status_code == 403
        assert (await client.put(f"/api/notifications/{note}/read", headers=h)).status_code == 403


async def test_faculty_message_reaches_every_semester_and_expires(client, db, school, auth_headers):
    res = await client.post("/api/notifications/", headers=auth_headers(school.admin), json={
        "title": "Faculty day", "message": "Friday", "scope": "faculty_specific", "target_faculty_id": school.faculty.id})
    assert res.json()["recipients_count"] == 2, res.text
    for inside in (school.student, school.other_semester):
        assert await _titles(client, auth_headers(inside)) == ["Faculty day"]
    assert await _titles(client, auth_headers(school.outsider)) == []
    await db.execute(text("UPDATE enhanced_notifications SET expires_at = now() - interval '1 hour'"))
    assert await _titles(client, auth_headers(school.student)) == []


async def test_reading_and_dismissing_are_per_user(client, school, auth_headers):
    admin, student = auth_headers(school.admin), auth_headers(school.student)
    ids = [(await client.post("/api/notifications/", headers=admin, json={"title": t, "message": "x"})).json()["notification_id"]
           for t in ("One", "Two", "Three")]
    assert (await client.post(f"/api/notifications/{ids[0]}/mark-read", headers=student)).status_code == 200
    assert (await client.post(f"/api/notifications/{ids[1]}/dismiss", headers=student)).status_code == 200
    everything = (await client.get("/api/notifications/inbox?only_unread=false", headers=student)).json()
    assert {n["title"]: n["is_read"] for n in everything} == {"One": True, "Three": False}
    assert (await client.post("/api/notifications/dismiss-all", headers=student)).status_code == 200
    assert (await client.get("/api/notifications/inbox?only_unread=false", headers=student)).json() == []
    assert sorted(await _titles(client, admin)) == ["One", "Three", "Two"]


async def test_individual_message_needs_a_recipient(client, school, auth_headers):
    h, body = auth_headers(school.admin), {"title": "Hi", "message": "x", "scope": "individual"}
    assert (await client.post("/api/notifications/", headers=h, json=body)).status_code == 400
    sent = await client.post("/api/notifications/", headers=h, json={**body, "target_user_id": school.student.user.id})
    assert sent.json()["recipients_count"] == 1
    assert await _titles(client, auth_headers(school.student)) == ["Hi"]
    assert await _titles(client, auth_headers(school.other_semester)) == []


# ------------------------------------------------------------------ staff notes

async def test_staff_notes_are_saved_and_hidden_from_students(client, school, auth_headers):
    url = f"/api/students/{school.student.id}/notes"
    assert (await client.post(url, headers=auth_headers(school.teacher), json={"note": "  Called home  "})).status_code == 201
    assert (await client.post(url, headers=auth_headers(school.admin), json={"note": "Agreed plan"})).status_code == 201
    notes = (await client.get(url, headers=auth_headers(school.admin))).json()
    assert [n["note"] for n in notes] == ["Agreed plan", "Called home"]
    assert all(n["author_name"] for n in notes)
    assert (await client.get(url, headers=auth_headers(school.student))).status_code == 403


async def test_staff_notes_validation_and_scope(client, school, auth_headers):
    h = auth_headers(school.teacher)
    assert (await client.post(f"/api/students/{school.outsider.id}/notes", headers=h, json={"note": "x"})).status_code == 403
    assert (await client.post(f"/api/students/{school.student.id}/notes", headers=h, json={"note": "   "})).status_code == 400
    assert (await client.post("/api/students/99999999/notes", headers=auth_headers(school.admin), json={"note": "x"})).status_code == 404
