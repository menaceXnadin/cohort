"""Rules the database itself enforces (migration q20261212_schema_cleanup).

The application already checks these, but the constraints are the guarantee: a bug, a race or a
manual SQL edit can no longer produce overlapping terms, records whose copied subject/date
disagree with their session, or audit rows with an unknown action.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from .conftest import MON, TUE, insert_record, insert_session

pytestmark = pytest.mark.integration


class TestTermsNeverOverlap:
    async def test_overlapping_active_term_is_rejected(self, db, env, factory):
        with pytest.raises(IntegrityError, match="ex_semester_configurations_no_overlap"):
            async with db.begin_nested():
                await factory.term(start_date=env.term.end_date - timedelta(days=5),
                                   end_date=env.term.end_date + timedelta(days=60), academic_year=2026,
                                   semester_number=2)

    async def test_inactive_or_adjacent_terms_are_allowed(self, db, env, factory):
        await factory.term(start_date=env.term.start_date, end_date=env.term.end_date, academic_year=2026,
                           semester_number=2, is_active=False)
        await factory.term(start_date=env.term.end_date + timedelta(days=1),
                           end_date=env.term.end_date + timedelta(days=90), academic_year=2026, semester_number=2)


class TestRecordMatchesSession:
    async def test_record_with_wrong_date_is_rejected(self, db, env, factory):
        session = await insert_session(factory, subject=env.subject, faculty=env.faculty, session_date=MON,
                                       status="held", term=env.term)
        with pytest.raises(IntegrityError, match="fk_attendance_session_snapshot"):
            async with db.begin_nested():
                await factory.attendance_record(student=env.s1, subject=session.subject_id, date=TUE,
                                                status="present", method="manual", session_id=session.id,
                                                source="teacher")

    async def test_record_with_wrong_subject_is_rejected(self, db, env, factory):
        session = await insert_session(factory, subject=env.subject, faculty=env.faculty, session_date=MON,
                                       status="held", term=env.term)
        with pytest.raises(IntegrityError, match="fk_attendance_session_snapshot"):
            async with db.begin_nested():
                await factory.attendance_record(student=env.s1, subject=env.subject2.id, date=MON,
                                                status="present", method="manual", session_id=session.id,
                                                source="teacher")

    async def test_matching_record_is_accepted(self, db, env, factory):
        session = await insert_session(factory, subject=env.subject, faculty=env.faculty, session_date=MON,
                                       status="held", term=env.term)
        await insert_record(factory, student=env.s1, session=session)


class TestAuditActions:
    async def test_unknown_audit_action_is_rejected(self, db, env):
        with pytest.raises(IntegrityError, match="ck_audit_action"):
            async with db.begin_nested():
                await db.execute(text("INSERT INTO attendance_audit_log (action) VALUES ('made_up_action')"))

    async def test_every_audit_action_enum_value_is_accepted(self, db, env):
        from app.models import AuditAction

        for action in AuditAction:
            await db.execute(text("INSERT INTO attendance_audit_log (action) VALUES (:a)"), {"a": action.value})
