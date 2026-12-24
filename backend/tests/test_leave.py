"""Leave (DOMAIN_RULES §5b): asking, deciding, and what approved leave does to attendance."""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select, text

from app.models import EnhancedNotification
from app.services.attendance_recording import Entry, record_attendance
from app.services.auto_absent_service import auto_absent_service
from app.services.domain_errors import DomainError

from .domain.conftest import MON, NEXT_MON, TUE, WED, at, audit_rows, env, get_session, insert_record, insert_session, patch_policy  # noqa: F401

pytestmark = pytest.mark.integration


@pytest.fixture
async def uni(client, db, env, factory, frozen_now, auth_headers):  # noqa: F811
    class U:
        pass

    u = U()
    frozen_now(at(MON, 8))
    u.env = env
    u.admin = auth_headers(env.admin)
    u.reader = auth_headers(await factory.admin(permissions=["manage_attendance"]))
    await db.commit()

    async def ask(person, start=MON, end=None, leave_type="sick", reason="Fever"):
        return await client.post("/api/leave", headers=auth_headers(person), json={
            "leave_type": leave_type, "start_date": str(start), "end_date": str(end or start), "reason": reason})

    async def decide(leave_id, approve=True, note=None, headers=None):
        return await client.post(f"/api/leave/{leave_id}/decision", headers=headers or u.admin, json={"approve": approve, "note": note})

    async def approved(person, start=MON, end=None):
        res = await ask(person, start, end)
        assert res.status_code == 200, res.text
        res = await decide(res.json()["id"])
        assert res.status_code == 200, res.text
        return res.json()

    async def cancel(leave_id):
        return await client.post(f"/api/leave/{leave_id}/cancel", headers=u.admin, json={"reason": "Wrong dates"})

    async def session(day=MON, status="held", **kw):
        return await insert_session(factory, subject=env.subject, faculty=env.faculty, session_date=day, status=status,
                                    teacher=env.teacher, term=env.term, **kw)

    async def records(session_id):
        rows = await db.execute(text("SELECT student_id, status::text, source, leave_request_id FROM attendance_records "
                                     "WHERE session_id = :s"), {"s": session_id})
        return {r[0]: tuple(r[1:]) for r in rows}

    async def mark(actor, sess, **statuses):
        res = await record_attendance(db, actor=actor.user, session=await get_session(db, sess.id), confirm_held=True,
                                      entries=[Entry(getattr(env, k).id, v) for k, v in statuses.items()])
        await db.commit()
        return res

    u.ask, u.decide, u.approved, u.cancel, u.session, u.records, u.mark = ask, decide, approved, cancel, session, records, mark
    u.headers = auth_headers
    return u


async def told(db, person):
    return (await db.execute(select(EnhancedNotification.title).where(
        EnhancedNotification.target_user_id == person.user_id).order_by(EnhancedNotification.id))).scalars().all()


async def test_asking_for_leave(client, db, uni):
    e = uni.env
    for start, end, code in ((WED, MON, "invalid_dates"), (MON, date(2026, 6, 1), "too_long"),
                             (date(2026, 2, 15), MON, "too_late"), (date(2026, 9, 1), None, "too_early")):
        res = await uni.ask(e.s1, start, end)
        assert (res.status_code, res.json()["detail"]["code"]) == (422, code)
    assert (await uni.ask(e.s1, reason="  ")).status_code == 422
    first = await uni.ask(e.s1, MON, WED)
    assert first.json()["status"] == "pending"
    assert (await uni.ask(e.s1, WED, NEXT_MON)).json()["detail"]["code"] == "overlapping_leave"
    assert (await uni.ask(e.s2, WED)).status_code == 200  # someone else's leave doesn't matter
    assert await told(db, e.admin) == ["Leave request", "Leave request"]

    mine = (await client.get("/api/leave/me", headers=uni.headers(e.s1))).json()
    assert [(r["days"], r["status"], r["can_withdraw"]) for r in mine["requests"]] == [(3, "pending", True)]
    # Withdrawn or rejected leave leaves its days free
    url = f"/api/leave/{first.json()['id']}/withdraw"
    assert (await client.post(url, headers=uni.headers(e.s2))).status_code == 404
    assert (await client.post(url, headers=uni.headers(e.s1))).json()["status"] == "cancelled"
    assert (await client.post(url, headers=uni.headers(e.s1))).status_code == 409
    assert (await uni.ask(e.s1, WED)).status_code == 200
    assert (await client.post("/api/leave", headers=uni.admin, json={
        "leave_type": "sick", "start_date": str(MON), "end_date": str(MON), "reason": "x"})).status_code == 403


async def test_only_leave_managers_see_and_decide(client, db, uni):
    leave = (await uni.ask(uni.env.s1)).json()["id"]
    for headers in (uni.reader, uni.headers(uni.env.teacher), uni.headers(uni.env.s1)):
        assert (await client.get("/api/leave", headers=headers)).status_code == 403
        assert (await client.get(f"/api/leave/{leave}", headers=headers)).status_code == 403
        assert (await uni.decide(leave, headers=headers)).status_code == 403
    listed = (await client.get("/api/leave", headers=uni.admin, params={"status": "pending", "role": "student"})).json()
    assert (listed["total"], listed["pending"], listed["requests"][0]["reason"]) == (1, 1, "Fever")
    assert (await client.get("/api/leave", headers=uni.admin, params={"search": "nobody%"})).json()["total"] == 0
    assert (await uni.decide(leave, approve=False)).json()["detail"]["code"] == "reason_required"
    assert (await uni.decide(leave, approve=False, note="Exam week")).json()["status"] == "rejected"
    assert (await uni.decide(leave)).json()["detail"]["code"] == "not_pending"
    assert await told(db, uni.env.s1) == ["Leave rejected"]


async def test_approval_excuses_absences_only(client, db, factory, uni, frozen_now):
    e = uni.env
    first, second = await uni.session(), await uni.session(TUE)
    after = await uni.session(WED)
    for sess, status, source in ((first, "absent", "system_auto"), (second, "present", "student_face"), (after, "absent", "teacher")):
        await insert_record(factory, student=e.s1, session=sess, status=status, source=source)
    await insert_record(factory, student=e.s2, session=first, status="absent", source="teacher")
    await db.commit()
    frozen_now(at(WED, 12))
    leave = (await uni.ask(e.s1, MON, TUE)).json()["id"]
    assert (await client.get(f"/api/leave/{leave}", headers=uni.admin)).json()["absences"] == 1
    assert (await uni.decide(leave)).json()["records_changed"] == 1
    assert (await uni.records(first.id)) == {e.s1.id: ("excused", "admin", leave), e.s2.id: ("absent", "teacher", None)}
    assert (await uni.records(second.id))[e.s1.id] == ("present", "student_face", None)
    assert (await uni.records(after.id))[e.s1.id] == ("absent", "teacher", None)
    audit = (await audit_rows(db, session_id=first.id))[-1]
    assert (audit["old_status"], audit["new_status"], audit["context"]) == ("absent", "excused", {"leave_request_id": leave})

    # Leave that has started can't be withdrawn; an admin cancels it and the absence counts again
    res = await client.post(f"/api/leave/{leave}/withdraw", headers=uni.headers(e.s1))
    assert res.json()["detail"]["code"] == "leave_started"
    assert (await uni.cancel(leave)).json()["records_changed"] == 1
    assert (await uni.records(first.id))[e.s1.id] == ("absent", "admin", None)
    assert await told(db, e.s1) == ["Leave approved", "Leave cancelled"]


async def test_cancelling_leave_keeps_what_an_admin_excused_or_corrected(db, uni, factory, frozen_now):
    e = uni.env
    by_hand, corrected = await uni.session(), await uni.session(TUE)
    await insert_record(factory, student=e.s1, session=by_hand, status="excused", source="admin")
    await insert_record(factory, student=e.s1, session=corrected, status="absent", source="teacher")
    await db.commit()
    frozen_now(at(WED, 12))
    leave = (await uni.approved(e.s1, MON, TUE))["id"]
    await uni.mark(e.admin, corrected, s1="present")
    assert (await uni.records(corrected.id))[e.s1.id] == ("present", "admin", None)
    assert (await uni.cancel(leave)).json()["records_changed"] == 0
    assert (await uni.records(by_hand.id))[e.s1.id][0] == "excused"
    assert (await uni.records(corrected.id))[e.s1.id][0] == "present"


async def test_finalizer_excuses_students_on_leave(db, uni, factory, frozen_now):
    e = uni.env
    leave = (await uni.approved(e.s1))["id"]
    held = await uni.session()
    # Two of the three students are on leave or away; the one who can come came, so turnout isn't low
    other = (await uni.approved(e.s2))["id"]
    await patch_policy(db, low_turnout_review_percentage=60)
    await insert_record(factory, student=e.s3, session=held, status="present", source="student_face")
    await db.commit()
    frozen_now(at(MON, 23))
    result = await auto_absent_service.finalize_session(db, held.id)
    assert (result["finalized"], result["students_affected"], result["records_created"]) == (True, 0, 2)
    assert await uni.records(held.id) == {e.s1.id: ("excused", "system_auto", leave), e.s2.id: ("excused", "system_auto", other),
                                          e.s3.id: ("present", "student_face", None)}
    assert (await uni.cancel(leave)).json()["records_changed"] == 1
    assert (await uni.records(held.id))[e.s1.id][0] == "absent"


async def test_registers_record_leave_as_excused(client, db, uni, frozen_now):
    e = uni.env
    leave = (await uni.approved(e.s1))["id"]
    frozen_now(at(MON, 9, 30))
    sess = await uni.session(status="scheduled")
    await db.commit()
    register = (await client.get(f"/api/attendance/sessions/{sess.id}/register", headers=uni.headers(e.teacher))).json()
    assert {s["student_id"]: s["on_leave"] for s in register["students"]} == {e.s1.id: True, e.s2.id: False, e.s3.id: False}

    # A teacher's "absent" is excused, and still shows that the class was held
    res = await uni.mark(e.teacher, sess, s1="absent")
    assert (res.statuses[e.s1.id], res.session_status) == ("excused", "held")
    assert (await uni.records(sess.id))[e.s1.id] == ("excused", "teacher", leave)
    assert (await uni.mark(e.teacher, sess, s1="absent")).unchanged == 1
    with pytest.raises(DomainError):  # without leave it stays an admin's decision
        await uni.mark(e.teacher, sess, s2="excused")
    # Coming to class anyway counts; an admin can insist on absent
    await uni.mark(e.teacher, sess, s1="present")
    assert (await uni.records(sess.id))[e.s1.id] == ("present", "teacher", None)
    await record_attendance(db, actor=e.admin.user, session=await get_session(db, sess.id), entries=[Entry(e.s1.id, "absent", "Was seen on campus")])
    assert (await uni.records(sess.id))[e.s1.id] == ("absent", "admin", None)


async def test_marking_the_rest_absent_skips_students_on_leave(db, uni, frozen_now):
    e = uni.env
    leave = (await uni.approved(e.s1))["id"]
    frozen_now(at(MON, 9, 30))
    sess = await uni.session(status="scheduled")
    await record_attendance(db, actor=e.admin.user, session=await get_session(db, sess.id), entries=[], mark_remaining_absent=True)
    assert await uni.records(sess.id) == {e.s1.id: ("excused", "admin", leave), e.s2.id: ("absent", "admin", None),
                                          e.s3.id: ("absent", "admin", None)}


async def test_teacher_leave_lists_the_classes(client, db, uni, frozen_now):
    e = uni.env
    monday = await uni.session(status="scheduled", schedule=e.mon_schedule)
    await db.commit()
    leave = (await uni.approved(e.teacher, MON, NEXT_MON))["id"]
    seen = (await client.get(f"/api/leave/{leave}", headers=uni.admin)).json()
    assert (seen["role"], seen["class_count"]) == ("teacher", 3)
    assert [c["date"] for c in seen["classes"]] == [str(MON), str(WED), str(NEXT_MON)]
    assert (await get_session(db, monday.id)).status == "scheduled"  # nothing is cancelled by itself
    assert await told(db, e.teacher) == ["Leave approved"]
