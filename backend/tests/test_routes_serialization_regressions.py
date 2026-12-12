"""Regression tests for endpoints that failed to serialise legal rows (found by the load profiler).

- ``GET /api/face-recognition/my-attendance``: rows written by the auto-absent finalizer have
  ``marked_by`` NULL, ``attendance_records.date`` is a DATE, ``marked_by`` is a users.id and the
  status can be ``excused``; all of these must serialise.
- ``GET /api/event-sessions/events/{id}/with-sessions``: ``academic_events`` stores DATE/TIME
  columns and an Enum ``event_type``; the response keeps ISO strings and the enum value.
- ``GET /api/notifications/``: a teacher gets the documented 403, not a 500.
"""
from __future__ import annotations

from datetime import date, time

import pytest

from app.models.calendar import EventSession

pytestmark = pytest.mark.integration


async def test_my_attendance_serialises_auto_absent_and_register_rows(client, db, factory, auth_headers):
    fac = await factory.faculty()
    subject = await factory.subject(faculty=fac, name="Alpha")
    teacher = await factory.teacher(faculty=fac)
    student = await factory.student(faculty=fac, semester=1)
    # Automatic absence: the finalizer writes marked_by=None and no confidence.
    await factory.attendance_record(student=student, subject=subject, date=date(2025, 3, 3), status="absent",
                                    method="other", marked_by=None, source="system_auto",
                                    location="AUTO_ABSENT_SYSTEM")
    # Register entry by a teacher (marked_by is a users.id), including an excused status.
    await factory.attendance_record(student=student, subject=subject, date=date(2025, 3, 4), status="excused",
                                    method="manual", marked_by=teacher, source="teacher")
    # Face check-in.
    await factory.attendance_record(student=student, subject=subject, date=date(2025, 3, 5), status="present",
                                    method="face", marked_by=student, confidence_score=87.5,
                                    source="student_face")
    await db.commit()

    res = await client.get("/api/face-recognition/my-attendance", headers=auth_headers(student))
    assert res.status_code == 200, res.text
    rows = res.json()
    assert [r["date"][:10] for r in rows] == ["2025-03-05", "2025-03-04", "2025-03-03"]
    by_date = {r["date"][:10]: r for r in rows}
    auto = by_date["2025-03-03"]
    assert auto["marked_by"] is None
    assert auto["status"] == "absent"
    assert auto["confidence_score"] is None
    assert auto["student_id"] == student.id and auto["subject_id"] == subject.id
    reg = by_date["2025-03-04"]
    assert reg["status"] == "excused"
    assert reg["marked_by"] == str(teacher.user.id)
    face = by_date["2025-03-05"]
    assert face["status"] == "present"
    assert face["confidence_score"] == 87.5
    for r in rows:
        assert r["subject"]["id"] == subject.id
        assert r["student"]["id"] == student.id


async def test_event_with_sessions_returns_iso_dates(client, db, factory, auth_headers):
    admin = await factory.admin()
    event = await factory.academic_event(event_type="SPECIAL_EVENT", start_date=date(2027, 2, 1),
                                         end_date=date(2027, 2, 2), start_time="09:00", end_time="12:00",
                                         title="Tech fest", created_by=admin.user)
    db.add(EventSession(parent_event_id=event.id, title="Keynote", start_time=time(9, 0), end_time=time(10, 0),
                        display_order=0, is_active=True, attendance_required=False))
    await db.commit()

    res = await client.get(f"/api/event-sessions/events/{event.id}/with-sessions", headers=auth_headers(admin))
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["start_date"] == "2027-02-01"
    assert body["end_date"] == "2027-02-02"
    assert body["start_time"] == "09:00:00"
    assert body["end_time"] == "12:00:00"
    assert body["event_type"] == "special_event"
    assert [s["title"] for s in body["sessions"]] == ["Keynote"]
    assert body["sessions"][0]["start_time"] == "09:00:00"


async def test_event_with_sessions_single_day_all_day_event(client, db, factory, auth_headers):
    admin = await factory.admin()
    event = await factory.holiday(start_date=date(2027, 3, 1), created_by=admin.user)
    await db.commit()

    res = await client.get(f"/api/event-sessions/events/{event.id}/with-sessions", headers=auth_headers(admin))
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["start_date"] == "2027-03-01"
    assert body["end_date"] is None and body["start_time"] is None and body["end_time"] is None
    assert body["sessions"] == []


async def test_notifications_list_rejects_teacher_with_403(client, db, factory, auth_headers):
    teacher = await factory.teacher()  # no faculty, no subjects, no notifications
    await db.commit()
    res = await client.get("/api/notifications/", headers=auth_headers(teacher))
    assert res.status_code == 403, res.text


async def test_notifications_list_empty_for_student_and_admin(client, db, factory, auth_headers):
    student = await factory.student()
    admin = await factory.admin()
    await db.commit()
    for who in (student, admin):
        res = await client.get("/api/notifications/", headers=auth_headers(who))
        assert res.status_code == 200, res.text
        assert res.json() == []


async def test_notification_mark_read_unknown_id_is_404(client, db, factory, auth_headers):
    student = await factory.student()
    await db.commit()
    res = await client.put("/api/notifications/999999/read", headers=auth_headers(student))
    assert res.status_code == 404, res.text
