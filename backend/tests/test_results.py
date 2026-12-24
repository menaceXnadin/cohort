"""Grading rules, marks entry, publishing and what students see (DOMAIN_RULES §10)."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.models import AuditLog, ResultSheet, Subject
from app.services.grading import GradingRules, gpa, grade

D = Decimal
RULES = GradingRules()
IN_TERM = datetime(2025, 4, 7, 9, 0)


# --- the arithmetic -------------------------------------------------------------------------

@pytest.mark.parametrize("internal, final, letter, points", [
    ("40", "60", "A", "4.0"),
    ("30", "60", "A", "4.0"),  # exactly 90
    ("29.99", "60", "A-", "3.7"),  # 89.99 isn't rounded up to the next grade
    ("20", "30", "B-", "2.7"),
    ("16", "24", "F", "0"),  # both parts passed, 40% in total
    ("40", "23.99", "F", "0"),  # 63.99% in total, but the final is below 40% of 60
    ("15.99", "60", "F", "0"),  # 75.99% in total, but the internal part is below 40% of 40
    ("16", "60", "B+", "3.3"),  # exactly the pass mark of a part is enough
])
def test_grade(internal, final, letter, points):
    got = grade(RULES, D(internal), D(final), False)
    assert (got.letter, got.points, got.passed) == (letter, D(points), letter != "F")


def test_missing_marks_have_no_grade_but_missing_the_final_is_a_fail():
    assert grade(RULES, None, D(50), False) is None
    assert grade(RULES, D(30), None, False) is None
    absent = grade(RULES, D(40), None, True)
    assert (absent.percentage, absent.letter, absent.passed) == (D("40.00"), "F", False)
    lenient = RULES.model_copy(update={"part_pass_percentage": D(0)})
    assert not grade(lenient, D(40), None, True).passed


def test_the_letter_uses_the_exact_percentage_not_the_rounded_one():
    rules = GradingRules(internal_max=7, final_max=993, part_pass_percentage=0)
    got = grade(rules, D(7), D("892.99"), False)  # 89.999%
    assert (got.percentage, got.letter) == (D("90.00"), "A-")


def test_gpa_is_weighted_by_credits_and_counts_failed_subjects():
    assert gpa([(D("4.0"), 3), (D("3.0"), 1)]) == D("3.75")
    assert gpa([(D("4.0"), 3), (D("0"), 3)]) == D("2.00")
    assert gpa([]) is None and gpa([(D("4.0"), 0)]) is None


@pytest.mark.parametrize("scale", [
    [("A", 50, 4), ("A", 0, 0)],  # same letter
    [("A", 50, 4), ("B", 60, 3), ("F", 0, 0)],  # not descending
    [("A", 80, 3), ("B", 60, 3), ("F", 0, 0)],  # same points
    [("A", 80, 4), ("F", 10, 0)],  # nothing for 0-10%
    [("A", 80, 4), ("D", 0, 1)],  # no failing grade
])
def test_a_scale_that_makes_no_sense_is_refused(scale):
    with pytest.raises(ValidationError):
        GradingRules(scale=[{"letter": a, "min_percentage": b, "points": c} for a, b, c in scale])


# --- marks entry and publishing --------------------------------------------------------------

@pytest.fixture
async def uni(db, factory, frozen_now, auth_headers):
    """One class of two students with two subjects; only `subject` is taught by `teacher`."""
    class U:
        pass

    u = U()
    frozen_now(IN_TERM)
    u.faculty = await factory.faculty()
    u.teacher_row, other = await factory.teacher(faculty=u.faculty), await factory.teacher(faculty=u.faculty)
    u.subject, u.second = await factory.subject(faculty=u.faculty), await factory.subject(faculty=u.faculty)
    u.ana = await factory.student(faculty=u.faculty, semester=1, enrolled_on=date(2025, 1, 1))
    u.bim = await factory.student(faculty=u.faculty, semester=1, enrolled_on=date(2025, 1, 1))
    u.elsewhere = await factory.student(faculty=u.faculty, semester=2, enrolled_on=date(2025, 1, 1))
    u.term = await factory.term(start_date="2025-02-03", end_date="2025-06-27", academic_year=2025)
    u.next_term = await factory.term(start_date="2025-09-01", end_date="2026-01-16", academic_year=2026)
    for subject, teacher, start, end in ((u.subject, u.teacher_row, "09:00", "10:00"), (u.second, other, "10:00", "11:00")):
        await factory.class_schedule(subject=subject, faculty=u.faculty, day_of_week="MONDAY", start_time=start,
                                     end_time=end, teacher=teacher, term=u.term)
    await factory.class_schedule(subject=u.subject, faculty=u.faculty, day_of_week="MONDAY", start_time="09:00",
                                 end_time="10:00", teacher=u.teacher_row, term=u.next_term)
    u.admin = auth_headers(await factory.admin())
    u.reader = auth_headers(await factory.admin(permissions=["manage_students"]))
    u.teacher, u.other = auth_headers(u.teacher_row), auth_headers(other)
    u.student = auth_headers(u.ana)
    u.ref = {"term_id": u.term.id, "faculty_id": u.faculty.id, "semester": 1, "subject_id": u.subject.id}
    u.full = [{"student_id": u.ana.id, "internal_marks": 35, "final_marks": 57.5},
              {"student_id": u.bim.id, "internal_marks": 20, "final_absent": True}]
    await db.commit()
    return u


async def _save(client, uni, entries, headers=None, ref=None):
    return await client.put("/api/results/sheet", headers=headers or uni.teacher, json={**(ref or uni.ref), "entries": entries})


async def _step(client, uni, name, headers, **extra):
    return await client.post(f"/api/results/sheet/{name}", headers=headers, json={**uni.ref, **extra})


async def _publish(client, uni):
    assert (await _save(client, uni, uni.full)).status_code == 200
    assert (await _step(client, uni, "submit", uni.teacher)).status_code == 200
    res = await _step(client, uni, "publish", uni.admin)
    assert res.status_code == 200, res.text
    return res.json()


@pytest.mark.integration
async def test_from_entry_to_the_students_page(client, db, uni):
    empty = (await client.get("/api/results/sheet", params=uni.ref, headers=uni.teacher)).json()
    assert empty["status"] == "not_started" and empty["can_edit"]
    assert {s["student_id"] for s in empty["students"]} == {uni.ana.id, uni.bim.id}
    assert (await db.execute(select(ResultSheet))).first() is None  # looking creates nothing

    saved = (await _save(client, uni, uni.full)).json()
    ana = next(s for s in saved["students"] if s["student_id"] == uni.ana.id)
    assert (saved["status"], ana["percentage"], ana["letter"], ana["grade_points"]) == ("draft", 92.5, "A", 4.0)
    assert (await client.get("/api/results/me", headers=uni.student)).json()["terms"] == []

    submitted = (await _step(client, uni, "submit", uni.teacher)).json()
    assert (submitted["status"], submitted["can_edit"], submitted["can_publish"]) == ("submitted", False, False)
    assert (await client.get("/api/results/me", headers=uni.student)).json()["terms"] == []
    assert (await _save(client, uni, uni.full)).json()["detail"]["code"] == "sheet_locked"

    assert (await _step(client, uni, "publish", uni.admin)).json()["status"] == "published"
    [term] = (await client.get("/api/results/me", headers=uni.student)).json()["terms"]
    assert (term["gpa"], term["credits"], term["credits_earned"], term["unpublished_subjects"]) == (4.0, 3, 3, 1)
    assert [(s["letter"], s["internal_max"], s["final_max"]) for s in term["subjects"]] == [("A", 40, 60)]
    [failed] = (await client.get(f"/api/results/students/{uni.bim.id}", headers=uni.reader)).json()["terms"]
    assert (failed["gpa"], failed["credits_earned"], failed["subjects"][0]["final_absent"]) == (0.0, 0, True)


@pytest.mark.integration
async def test_sending_back_hides_the_results_and_needs_a_reason(client, uni):
    await _publish(client, uni)
    assert (await _step(client, uni, "return", uni.admin)).status_code == 422
    back = (await _step(client, uni, "return", uni.admin, reason="Check the second paper")).json()
    assert (back["status"], back["note"]) == ("draft", "Check the second paper")
    assert (await client.get("/api/results/me", headers=uni.student)).json()["terms"] == []
    assert (await _save(client, uni, [{"student_id": uni.ana.id, "internal_marks": 30, "final_marks": 40}])).status_code == 200
    assert (await _step(client, uni, "submit", uni.teacher)).json()["note"] is None


@pytest.mark.integration
async def test_new_rules_and_credits_never_change_a_published_grade(client, db, uni):
    await _publish(client, uni)
    rules = {**RULES.to_json(), "internal_max": 50, "final_max": 50,
             "scale": [{"letter": "P", "min_percentage": 40, "points": 1}, {"letter": "N", "min_percentage": 0, "points": 0}]}
    assert (await client.put("/api/results/grading-rules", headers=uni.admin, json=rules)).status_code == 200
    (await db.get(Subject, uni.subject.id)).credits = 6
    await db.commit()

    async def mine():
        [term] = (await client.get("/api/results/me", headers=uni.student)).json()["terms"]
        return term["credits"], term["subjects"][0]["letter"], term["subjects"][0]["final_max"]

    assert await mine() == (3, "A", 60)
    # A corrected sheet is graded by the rules it was first published with.
    await _step(client, uni, "return", uni.admin, reason="Correction")
    await _step(client, uni, "submit", uni.teacher)
    assert (await _step(client, uni, "publish", uni.admin)).status_code == 200
    assert await mine() == (3, "A", 60)
    # A sheet that was never published uses the new ones.
    second = await client.get("/api/results/sheet", params={**uni.ref, "subject_id": uni.second.id}, headers=uni.other)
    assert second.json()["rules"]["internal_max"] == 50


@pytest.mark.integration
async def test_invalid_marks_change_nothing(client, db, uni):
    ana = {"student_id": uni.ana.id}
    good = {"student_id": uni.bim.id, "internal_marks": 30}
    for bad in ({**ana, "internal_marks": 40.5}, {**ana, "final_marks": 61}, {**ana, "final_marks": 10, "final_absent": True},
                {"student_id": uni.elsewhere.id, "internal_marks": 10}, good):
        res = await _save(client, uni, [good, bad])
        assert res.status_code == 400, res.text
        assert res.json()["detail"]["code"] == "invalid_entries"
    assert (await _save(client, uni, [{**ana, "internal_marks": -1}])).status_code == 422
    sheet = (await client.get("/api/results/sheet", params=uni.ref, headers=uni.teacher)).json()
    assert all(s["internal_marks"] is None for s in sheet["students"])


@pytest.mark.integration
async def test_incomplete_or_too_high_marks_cannot_be_submitted(client, uni):
    assert (await _step(client, uni, "submit", uni.teacher)).json()["detail"]["code"] == "marks_missing"
    await _save(client, uni, uni.full[:1])
    missing = (await _step(client, uni, "submit", uni.teacher)).json()["detail"]
    assert (missing["code"], missing["details"]["count"]) == ("marks_missing", 1)
    await _save(client, uni, uni.full)
    await client.put("/api/results/grading-rules", headers=uni.admin, json={**RULES.to_json(), "internal_max": 30})
    assert (await _step(client, uni, "submit", uni.teacher)).json()["detail"]["code"] == "marks_too_high"


@pytest.mark.integration
async def test_who_may_do_what(client, uni):
    get = lambda headers, ref=uni.ref: client.get("/api/results/sheet", params=ref, headers=headers)  # noqa: E731
    assert [(await get(h)).status_code for h in (uni.teacher, uni.other, uni.reader, uni.admin, uni.student)] == [
        200, 403, 200, 200, 403]
    assert not (await get(uni.reader)).json()["can_edit"]
    assert [(await _save(client, uni, uni.full, h)).status_code for h in (uni.other, uni.reader, uni.student, uni.admin)] == [
        403, 403, 403, 200]
    assert (await _step(client, uni, "publish", uni.admin)).json()["detail"]["code"] == "not_submitted"
    assert (await _step(client, uni, "submit", uni.teacher)).status_code == 200
    assert (await _step(client, uni, "publish", uni.teacher)).status_code == 403
    assert (await _step(client, uni, "return", uni.reader, reason="Because")).status_code == 403
    assert (await client.get(f"/api/results/students/{uni.ana.id}", headers=uni.student)).status_code == 403
    assert (await client.put("/api/results/grading-rules", headers=uni.reader, json=RULES.to_json())).status_code == 403
    # Not in the timetable, and not started yet.
    assert (await get(uni.admin, {**uni.ref, "semester": 2})).status_code == 404
    assert (await get(uni.teacher, {**uni.ref, "term_id": uni.next_term.id})).json()["detail"]["code"] == "term_not_started"


@pytest.mark.integration
async def test_the_class_is_the_one_at_the_end_of_the_term(client, uni, frozen_now):
    """After promotion the class sits in semester 2, but last term's marks are still theirs."""
    frozen_now(datetime(2025, 7, 7, 9, 0))
    res = await client.post(f"/api/promotions/{uni.faculty.id}", headers=uni.admin, json={
        "repeating_student_ids": [], "expected_students": 3, "accepted_warnings": []})
    assert res.status_code == 200, res.text
    sheet = (await client.get("/api/results/sheet", params=uni.ref, headers=uni.teacher)).json()
    assert {s["student_id"] for s in sheet["students"]} == {uni.ana.id, uni.bim.id}
    assert sheet["can_edit"]


@pytest.mark.integration
async def test_class_list(client, uni):
    async def listed(headers, **params):
        page = (await client.get("/api/results/classes", params=params, headers=headers)).json()
        return page["total"], [(c["subject_id"], c["status"], c["students_entered"]) for c in page["classes"]]

    assert (await listed(uni.admin))[0] == 2  # the current term by default
    assert await listed(uni.teacher) == (1, [(uni.subject.id, "not_started", 0)])
    await _save(client, uni, uni.full)
    assert await listed(uni.admin, status="draft") == (1, [(uni.subject.id, "draft", 2)])
    assert await listed(uni.admin, status="not_started") == (1, [(uni.second.id, "not_started", 0)])
    assert (await listed(uni.admin, semester=2))[0] == 0
    assert len((await listed(uni.admin, limit=1))[1]) == 1


@pytest.mark.integration
async def test_changes_are_logged_with_names_and_only_when_something_changed(client, db, uni):
    await _publish(client, uni)
    rows = (await db.execute(select(AuditLog).where(AuditLog.entity_type.in_(["student_result", "result_sheet"]))
                             .order_by(AuditLog.id))).scalars().all()
    marks = [r for r in rows if r.entity_type == "student_result"]
    assert len(marks) == 2 and all(uni.subject.name in r.summary for r in rows)
    assert any(uni.ana.student_id in r.summary for r in marks)
    assert [r.changes["status"]["new"] for r in rows if r.entity_type == "result_sheet" and r.action == "updated"] == [
        "submitted", "published"]
    before = len(rows)
    await _step(client, uni, "return", uni.admin, reason="Again")
    await _save(client, uni, uni.full)
    after = (await db.execute(select(AuditLog.id).where(AuditLog.entity_type.in_(["student_result", "result_sheet"])))).all()
    assert len(after) == before + 1  # only the return; the same marks again aren't a change


@pytest.mark.integration
async def test_a_subject_or_faculty_with_results_cannot_be_deleted(client, uni):
    await _save(client, uni, uni.full)
    subject = await client.delete(f"/api/subjects/{uni.subject.id}", headers=uni.admin)
    faculty = await client.delete(f"/api/faculties/{uni.faculty.id}?force=true", headers=uni.admin)
    assert (subject.status_code, faculty.status_code) == (409, 409)


@pytest.mark.integration
async def test_rules_that_make_no_sense_are_refused(client, uni):
    bad = {**RULES.to_json(), "scale": [{"letter": "A", "min_percentage": 50, "points": 4}] * 2}
    res = await client.put("/api/results/grading-rules", headers=uni.admin, json=bad)
    assert res.status_code == 422 and "own letter" in res.text
    assert (await client.get("/api/results/grading-rules", headers=uni.teacher)).json() == RULES.to_json()
