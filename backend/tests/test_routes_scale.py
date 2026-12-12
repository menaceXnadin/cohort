"""Scale fixes on list/count routes: bounded pages, cheap counts, no duplicated rows.

Covers ``/attendance-with-details/`` pagination, ``table_row_count``, the sidebar's
``present_today``, the faculty cascade-preview attendance count, ``/api/attendance`` (semester
filter + several cancelled-class events on one day) and ``/teacher/subjects/{id}/attendance``.
"""
from __future__ import annotations

from datetime import date, datetime, time

import pytest
from sqlalchemy import text

pytestmark = pytest.mark.integration


async def _session(factory, cohort, d: date, status: str = "held", *, subject=None, start=time(9, 0)):
    subject = subject or cohort.subject
    return await factory.insert("class_sessions", {
        "subject_id": subject.id,
        "faculty_id": cohort.faculty.id,
        "semester": cohort.semester,
        "term_id": cohort.term.id,
        "session_date": d,
        "start_time": start,
        "end_time": time(start.hour + 1, 0),
        "teacher_id": cohort.teacher.id,
        "status": status,
        "kind": "regular",
    })


async def _record(factory, student, session, status="present", *, excluded=False):
    return await factory.attendance_record(
        student=student, subject=session.subject_id, date=session.session_date, status=status,
        session_id=session.id, source="teacher", excluded_from_metrics=excluded,
        exclusion_reason="test" if excluded else None,
    )


async def _second_cohort(factory, term, semester: int = 1):
    """Another faculty's cohort in the same term (a second ``factory.cohort`` would overlap terms)."""
    from types import SimpleNamespace

    faculty = await factory.faculty()
    subject = await factory.subject(faculty=faculty)
    teacher = await factory.teacher(faculty=faculty)
    student = await factory.student(faculty=faculty, semester=semester)
    await factory.class_schedule(subject=subject, faculty=faculty, semester=semester, teacher=teacher)
    return SimpleNamespace(faculty=faculty, subject=subject, teacher=teacher, students=[student],
                           term=term, semester=semester)


async def _get(client, url, headers, expected=200):
    resp = await client.get(url, headers=headers)
    assert resp.status_code == expected, f"{url}: {resp.status_code} {resp.text[:500]}"
    return resp.json()


# ----------------------------------------------------------------- attendance-with-details


@pytest.fixture
async def five_records(factory):
    cohort = await factory.cohort(n_students=1)
    student = cohort.students[0]
    records = []
    for day in (6, 8, 13, 15, 20):
        s = await _session(factory, cohort, date(2025, 1, day))
        records.append(await _record(factory, student, s))
    return cohort, student, records


async def test_details_default_page_and_newest_first(five_records, factory, client, auth_headers):
    cohort, student, records = five_records
    admin = await factory.admin()
    body = await _get(client, "/api/attendance-with-details/", auth_headers(admin))
    assert body["total_records"] == 5 and body["returned"] == 5
    assert body["skip"] == 0 and body["limit"] == 100 and body["has_more"] is False
    assert [r["id"] for r in body["attendance"]] == [r.id for r in reversed(records)]
    first = body["attendance"][0]
    assert first["student_id"] == student.student_id and first["subject_code"] == cohort.subject.code


async def test_details_skip_limit_and_date_filters(five_records, factory, client, auth_headers):
    _, _, records = five_records
    h = auth_headers(await factory.admin())
    page = await _get(client, "/api/attendance-with-details/?limit=2", h)
    assert [r["id"] for r in page["attendance"]] == [records[4].id, records[3].id]
    assert page["total_records"] == 5 and page["has_more"] is True
    last = await _get(client, "/api/attendance-with-details/?skip=4&limit=2", h)
    assert [r["id"] for r in last["attendance"]] == [records[0].id] and last["has_more"] is False
    ranged = await _get(client, "/api/attendance-with-details/?start_date=2025-01-08&end_date=2025-01-15", h)
    assert ranged["total_records"] == 3
    assert {r["id"] for r in ranged["attendance"]} == {records[1].id, records[2].id, records[3].id}
    await _get(client, "/api/attendance-with-details/?limit=1001", h, expected=422)
    await _get(client, "/api/attendance-with-details/?limit=0", h, expected=422)


async def test_details_scopes_teacher_and_student(five_records, factory, client, auth_headers):
    cohort, student, _ = five_records
    other = await _second_cohort(factory, cohort.term)
    s = await _session(factory, other, date(2025, 1, 6))
    await _record(factory, other.students[0], s)

    teacher_view = await _get(client, "/api/attendance-with-details/", auth_headers(cohort.teacher))
    assert teacher_view["total_records"] == 5
    assert {r["student_id"] for r in teacher_view["attendance"]} == {student.student_id}

    own = await _get(client, "/api/attendance-with-details/?limit=3", auth_headers(student))
    assert own["total_records"] == 5 and own["returned"] == 3 and own["has_more"] is True


# ----------------------------------------------------------------------- table_row_count


async def test_table_row_count_exact_below_threshold_and_estimate_above(five_records, db, monkeypatch):
    from app.api.routes import comprehensive
    from app.models import AttendanceRecord

    exact = (await db.execute(text("SELECT count(*) FROM attendance_records"))).scalar()
    assert await comprehensive.table_row_count(db, AttendanceRecord) == exact

    # Above the threshold the planner estimate is used; after ANALYZE it reflects the table.
    await db.execute(text("ANALYZE attendance_records"))
    monkeypatch.setattr(comprehensive, "ROW_ESTIMATE_THRESHOLD", 1)
    estimate = await comprehensive.table_row_count(db, AttendanceRecord)
    assert isinstance(estimate, int) and estimate >= 1


# -------------------------------------------------------------------- sidebar present_today


async def test_sidebar_present_today_counts_distinct_attending_students(factory, client, auth_headers, frozen_now):
    frozen_now(datetime(2025, 1, 13, 15, 0))  # Monday, after both classes
    cohort = await factory.cohort(n_students=0)
    s1, s2, s3, s4 = [await factory.student(faculty=cohort.faculty, semester=cohort.semester,
                                            enrolled_on=date(2025, 1, 6)) for _ in range(4)]
    morning = await _session(factory, cohort, date(2025, 1, 13))
    noon = await _session(factory, cohort, date(2025, 1, 13), start=time(11, 0))
    await _record(factory, s1, morning, "present")
    await _record(factory, s1, noon, "present")          # same student twice -> counted once
    await _record(factory, s2, morning, "late")           # late counts as attended (default policy)
    await _record(factory, s3, morning, "absent")         # not attended
    await _record(factory, s4, morning, "present", excluded=True)  # excluded from metrics
    yesterday = await _session(factory, cohort, date(2025, 1, 12))
    await _record(factory, s3, yesterday, "present")      # another day

    body = await _get(client, "/api/sidebar/stats", auth_headers(await factory.admin()))
    assert body["present_today"] == 2
    assert body["total_attendance_records"] == 6
    assert body["has_data"] is True and body["attendance_rate"] == 75.0  # 3 attended of 4 considered


# ------------------------------------------------------------------ faculty cascade-preview


async def test_cascade_preview_counts_each_referencing_record_once(factory, client, auth_headers):
    cohort = await factory.cohort(n_students=1)
    own = cohort.students[0]
    outsider_cohort = await _second_cohort(factory, cohort.term)
    outsider = outsider_cohort.students[0]
    foreign_subject = outsider_cohort.subject

    s1 = await _session(factory, cohort, date(2025, 1, 6))
    s2 = await _session(factory, cohort, date(2025, 1, 8))
    await _record(factory, own, s1)                       # own student, own subject
    await _record(factory, own, s2)
    await _record(factory, outsider, s1)                  # other faculty's student, own subject
    foreign = await _session(factory, outsider_cohort, date(2025, 1, 6), subject=foreign_subject)
    await _record(factory, own, foreign)                  # own student, other faculty's subject
    await _record(factory, outsider, foreign)             # unrelated: not counted
    await factory.attendance_record(student=outsider, subject=cohort.subject, date=date(2025, 1, 10))  # legacy

    body = await _get(client, f"/api/faculties/{cohort.faculty.id}/cascade-preview", auth_headers(await factory.admin()))
    assert body["references"]["attendance_records"] == 5
    assert body["blockers"]["attendance_records"] == 5 and body["can_delete"] is False


# ------------------------------------------------------------------------- /api/attendance


async def test_attendance_list_semester_filter_and_multiple_cancel_events(factory, client, auth_headers):
    cohort = await factory.cohort(n_students=2, semester=3)
    a, b = cohort.students
    s1 = await _session(factory, cohort, date(2025, 1, 6))
    s2 = await _session(factory, cohort, date(2025, 1, 8))
    for st in (a, b):
        await _record(factory, st, s1)
        await _record(factory, st, s2, "absent")
    # Two active cancelled-class events for the subject on 01-06 must not duplicate rows.
    await factory.cancelled_class(start_date=date(2025, 1, 6), subject=cohort.subject)
    await factory.cancelled_class(start_date=date(2025, 1, 6), subject=cohort.subject)
    h = auth_headers(await factory.admin())

    body = await _get(client, f"/api/attendance?subject_id={cohort.subject.id}&semester=3", h)
    assert body["total"] == 4 and len(body["records"]) == 4
    assert len({r["id"] for r in body["records"]}) == 4
    assert [r["date"] for r in body["records"]] == ["2025-01-08", "2025-01-08", "2025-01-06", "2025-01-06"]
    assert [r["is_cancelled"] for r in body["records"]] == [False, False, True, True]

    none = await _get(client, f"/api/attendance?subject_id={cohort.subject.id}&semester=4", h)
    assert none["total"] == 0 and none["records"] == []

    paged = await _get(client, f"/api/attendance?subject_id={cohort.subject.id}&limit=3&skip=0", h)
    assert paged["total"] == 4 and len(paged["records"]) == 3 and paged["hasMore"] is True


# ----------------------------------------------------- /teacher/subjects/{id}/attendance


async def test_teacher_subject_attendance_rows(factory, client, auth_headers):
    cohort = await factory.cohort(n_students=2)
    a, b = cohort.students
    s1 = await _session(factory, cohort, date(2025, 1, 6))
    s2 = await _session(factory, cohort, date(2025, 1, 8))
    r1 = await _record(factory, a, s1, "late")
    r2 = await _record(factory, b, s1, "present")
    r3 = await _record(factory, a, s2, "absent")
    h = auth_headers(cohort.teacher)

    rows = await _get(client, f"/api/teacher/subjects/{cohort.subject.id}/attendance", h)
    assert [r["id"] for r in rows] == [r3.id, r1.id, r2.id]  # newest date first, then id
    first = rows[0]
    assert first["student_id"] == a.student_id and first["student_name"] == a.user.full_name
    assert first["status"] == "absent" and first["method"] == "manual" and first["date"] == "2025-01-08"
    assert first["session_id"] == s2.id and first["session_status"] == "held" and first["source"] == "teacher"
    assert first["excluded_from_metrics"] is False and first["confidence_score"] is None

    ranged = await _get(client, f"/api/teacher/subjects/{cohort.subject.id}/attendance?start_date=2025-01-07", h)
    assert [r["id"] for r in ranged] == [r3.id]
