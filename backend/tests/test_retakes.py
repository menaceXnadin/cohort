"""Retakes, CGPA and transcripts (DOMAIN_RULES §10a)."""
from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy import select

from app.models import AuditLog, Student, User
from app.services.class_sessions import roster_conditions

pytestmark = pytest.mark.integration

IN_SPRING, IN_AUTUMN = datetime(2025, 4, 7, 9, 0), datetime(2025, 10, 6, 9, 0)


@pytest.fixture
async def uni(client, db, factory, frozen_now, auth_headers):
    """Ana failed Maths (3 credits) and passed Physics (1 credit) in spring, then moved to semester 2.
    In autumn, semester 1 has Maths again and semester 2 has Chemistry."""
    class U:
        pass

    u = U()
    frozen_now(IN_SPRING)
    u.faculty = await factory.faculty()
    u.maths, u.physics, u.chemistry = [await factory.subject(faculty=u.faculty, credits=c) for c in (3, 1, 3)]
    u.ana, u.bim = [await factory.student(faculty=u.faculty, semester=1, enrolled_on=date(2025, 1, 1)) for _ in range(2)]
    u.spring = await factory.term(start_date="2025-02-03", end_date="2025-06-27", academic_year=2025)
    u.autumn = await factory.term(start_date="2025-09-01", end_date="2026-01-16", academic_year=2026)
    for term, subject, semester, start in ((u.spring, u.maths, 1, 9), (u.spring, u.physics, 1, 10),
                                           (u.autumn, u.maths, 1, 9), (u.autumn, u.chemistry, 2, 9)):
        await factory.class_schedule(subject=subject, faculty=u.faculty, day_of_week="MONDAY", start_time=f"{start:02}:00",
                                     end_time=f"{start:02}:45", semester=semester, term=term)
    u.admin, u.student = auth_headers(await factory.admin()), auth_headers(u.ana)
    u.reader = auth_headers(await factory.admin(permissions=["manage_students"]))
    await db.commit()

    def ref(term, subject, semester=1):
        return {"term_id": term.id, "faculty_id": u.faculty.id, "semester": semester, "subject_id": subject.id}

    async def publish(where, marks):
        entries = [{"student_id": s.id, "internal_marks": i, "final_marks": f} for s, i, f in marks]
        for method, path, body in (("PUT", "", {"entries": entries}), ("POST", "/submit", {}), ("POST", "/publish", {})):
            res = await client.request(method, f"/api/results/sheet{path}", headers=u.admin, json={**where, **body})
            assert res.status_code == 200, res.text

    async def register(where=None, student=None, headers=None):
        return await client.post("/api/results/retakes", headers=headers or u.admin,
                                 json={**(where or ref(u.autumn, u.maths)), "student_id": (student or u.ana).id})

    async def mine():
        return (await client.get("/api/results/me", headers=u.student)).json()

    u.ref, u.publish, u.register, u.mine = ref, publish, register, mine
    await publish(ref(u.spring, u.maths), [(u.ana, 30, 10), (u.bim, 30, 50)])
    await publish(ref(u.spring, u.physics), [(u.ana, 40, 60), (u.bim, 40, 60)])
    frozen_now(IN_AUTUMN)
    for s in (u.ana, u.bim):
        assert (await client.put(f"/api/students/{s.id}", headers=u.admin, json={"semester": 2})).status_code == 200
    return u


async def test_a_passed_retake_replaces_the_failure_in_the_cgpa(client, uni):
    before = await uni.mine()
    assert (before["cgpa"], before["credits"], before["credits_earned"], before["subjects_to_pass"]) == (1.0, 4, 1, 1)

    assert (await uni.register()).status_code == 200
    [waiting] = (await uni.mine())["retakes"]
    assert (waiting["subject_id"], waiting["term_id"], waiting["semester"]) == (uni.maths.id, uni.autumn.id, 1)
    [row] = (await client.get("/api/results/sheet", params=uni.ref(uni.autumn, uni.maths), headers=uni.admin)).json()["students"]
    assert (row["student_id"], row["in_class"], row["retake"], row["earlier_internal"]) == (
        uni.ana.id, True, True, {"marks": 30.0, "max": 40})

    await uni.publish(uni.ref(uni.autumn, uni.maths), [(uni.ana, 30, 50)])  # 80% -> 3.7
    after = await uni.mine()
    # (3.7*3 + 4.0*1) / 4; the failed attempt stays in the record and in its term's GPA.
    assert (after["cgpa"], after["credits"], after["credits_earned"], after["subjects_to_pass"]) == (3.78, 4, 4, 0)
    autumn, spring = after["terms"]
    assert (spring["gpa"], spring["credits_earned"]) == (1.0, 1)
    assert {(s["subject_id"], s["letter"], s["counted"]) for s in spring["subjects"]} == {
        (uni.maths.id, "F", False), (uni.physics.id, "A", True)}
    # Shown under the class the student is in, which still has Chemistry to come.
    assert (autumn["semester"], autumn["unpublished_subjects"]) == (2, 1)
    assert [(s["retake"], s["counted"]) for s in autumn["subjects"]] == [(True, True)]
    assert after["retakes"] == []


async def test_retake_and_own_subjects_share_the_term(client, uni):
    await uni.register()
    await uni.publish(uni.ref(uni.autumn, uni.chemistry, 2), [(uni.ana, 40, 60), (uni.bim, 40, 60)])
    autumn = (await uni.mine())["terms"][0]
    assert (autumn["gpa"], autumn["unpublished_subjects"]) == (4.0, 1)  # the retake is still to come
    await uni.publish(uni.ref(uni.autumn, uni.maths), [(uni.ana, 30, 10)])  # failed again
    record = await uni.mine()
    assert (record["terms"][0]["gpa"], record["terms"][0]["unpublished_subjects"]) == (2.0, 0)
    assert (len(record["terms"]), record["subjects_to_pass"]) == (2, 1)


async def test_the_list_of_subjects_still_to_pass(client, uni):
    async def listed(**params):
        page = (await client.get("/api/results/retakes", params=params, headers=uni.reader)).json()
        assert page["total"] == len(page["items"])
        return [(i["student_id"], i["subject_id"], i["retake"] is not None) for i in page["items"]]

    assert await listed() == [(uni.ana.id, uni.maths.id, False)]
    assert await listed(search=uni.bim.student_id) == []
    await uni.register()
    assert await listed(registered=True) == [(uni.ana.id, uni.maths.id, True)]
    assert await listed(registered=False) == []
    await uni.publish(uni.ref(uni.autumn, uni.maths), [(uni.ana, 30, 10)])
    assert await listed(registered=False) == [(uni.ana.id, uni.maths.id, False)]  # failed again: once in the list


async def test_what_cannot_be_registered(client, uni):
    async def refused(**kw):
        res = await uni.register(**kw)
        return res.status_code, res.json()["detail"]["code"]

    assert await refused(student=uni.bim) == (409, "retake_not_needed")
    assert await refused(where=uni.ref(uni.autumn, uni.physics)) == (409, "retake_not_needed")
    assert await refused(where=uni.ref(uni.spring, uni.maths)) == (404, "class_not_found")  # that term has ended
    assert await refused(headers=uni.reader) == (403, "permission_required")
    assert (await uni.register()).status_code == 200
    assert await refused() == (409, "already_registered")
    options = (await client.get("/api/results/retakes/classes", params={"subject_id": uni.maths.id}, headers=uni.reader)).json()
    assert [(o["term_id"], o["semester"]) for o in options] == [(uni.autumn.id, 1)]


async def test_a_repeater_is_graded_with_their_class(client, uni):
    await client.put(f"/api/students/{uni.ana.id}", headers=uni.admin, json={"semester": 1})
    res = await uni.register()
    assert (res.status_code, res.json()["detail"]["code"]) == (409, "already_in_class")


async def test_cancelling(client, db, uni):
    first = (await uni.register()).json()["id"]
    assert (await client.delete(f"/api/results/retakes/{first}", headers=uni.reader)).status_code == 403
    assert (await client.delete(f"/api/results/retakes/{first}", headers=uni.admin)).status_code == 200
    assert (await client.delete(f"/api/results/retakes/{first}", headers=uni.admin)).status_code == 404
    second = (await uni.register()).json()["id"]
    await client.put("/api/results/sheet", headers=uni.admin, json={
        **uni.ref(uni.autumn, uni.maths), "entries": [{"student_id": uni.ana.id, "internal_marks": 5}]})
    kept = await client.delete(f"/api/results/retakes/{second}", headers=uni.admin)
    assert (kept.status_code, kept.json()["detail"]["code"]) == (409, "has_marks")
    actions = (await db.execute(select(AuditLog.action, AuditLog.summary).where(AuditLog.entity_type == "subject_retake")
                                .order_by(AuditLog.id))).all()
    assert [a for a, _ in actions] == ["created", "deleted", "created"]
    assert all(uni.ana.student_id in text for _, text in actions)


async def test_a_retaking_student_is_not_on_the_attendance_register(db, uni):
    await uni.register()
    roster = await db.execute(select(Student.id).join(User, User.id == Student.user_id)
                              .where(*roster_conditions(uni.faculty.id, 1, IN_AUTUMN.date())))
    assert uni.ana.id not in roster.scalars().all()


async def test_transcript_names_the_student(client, uni):
    record = (await client.get(f"/api/results/students/{uni.ana.id}", headers=uni.reader)).json()
    assert (record["student"]["student_number"], record["student"]["faculty_name"], record["issued_on"]) == (
        uni.ana.student_id, uni.faculty.name, "2025-10-06")
    assert record["cgpa"] == (await uni.mine())["cgpa"]
