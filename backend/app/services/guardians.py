"""Guardians: parents and others who may look at a student's records, but change nothing (DOMAIN_RULES §14).

The only writer of ``guardian_links``. The office links a guardian to a student; the account is made
with the first link and switched off when the last one goes. What a guardian may call is decided in
``app.api.dependencies``: every endpoint refuses them unless it asks for ``get_current_guardian``.
"""
from __future__ import annotations

import secrets
from datetime import datetime
from typing import Any, NamedTuple, Optional

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.core.clock import utc_now
from app.core.security import aget_password_hash
from app.models import (
    AttendanceRecord, AttendanceStatus, ClassSession, Faculty, GuardianLink, PasswordResetToken, SessionStatus, Student,
    Subject, User, UserRole,
)
from app.services import audit_log, auth_sessions, email_outbox
from app.services.domain_errors import conflict, not_found

RELATIONS = ("father", "mother", "spouse", "guardian", "other")
#: Shown in the class history. Only classes that were held are, without records left out of the percentages.
STATUSES = ("present", "late", "absent", "excused")


class SetupLink(NamedTuple):
    url: str
    expires_at: datetime


async def _setup_link(db, user: User) -> SetupLink:
    """A fresh link to choose a password, also sent by email; the ones given out before stop working."""
    await db.execute(update(PasswordResetToken).where(
        PasswordResetToken.user_id == user.id, PasswordResetToken.is_used.is_(False)).values(is_used=True))
    token, raw = auth_sessions.new_reset_token(user.id, "setup")
    db.add(token)
    await db.flush()
    await email_outbox.enqueue_setup_links(db, [user.id])
    return SetupLink(auth_sessions.reset_url(raw), token.expires_at)


async def _student(db, student_id: int) -> tuple[Student, User]:
    row = (await db.execute(select(Student, User).join(User, User.id == Student.user_id).where(Student.id == student_id))).first()
    if row is None:
        raise not_found("student")
    return row[0], row[1]


async def add(db, student_id: int, *, full_name: str, email: str, relation: str, use_existing: bool,
              actor_id: int) -> tuple[GuardianLink, Optional[SetupLink]]:
    """Let a guardian see a student. The link to choose a password is only for a new (or switched off) account.

    An address that is already a guardian's must be confirmed with ``use_existing``: a typing mistake
    would otherwise show this student's records to another family."""
    student, person = await _student(db, student_id)
    if not person.is_active:
        raise conflict("student_removed", f"{person.full_name} was removed. Restore the student first.")
    guardian = (await db.execute(
        select(User).where(func.lower(User.email) == email.lower()).with_for_update())).scalars().first()
    setup = None
    if guardian is None:
        # Nobody knows this password; the guardian sets their own through the link.
        guardian = User(email=email, full_name=full_name, role=UserRole.guardian, is_active=True,
                        hashed_password=await aget_password_hash(secrets.token_urlsafe(32)))
        db.add(guardian)
        try:
            await db.flush()
        except IntegrityError:
            raise conflict("email_in_use", "An account with this email was just added. Try again.") from None
        setup = await _setup_link(db, guardian)
    elif guardian.role != UserRole.guardian:
        raise conflict("email_in_use", "This email belongs to an account of a student or of staff. Use another email.")
    elif not guardian.is_active:
        guardian.is_active, guardian.full_name = True, full_name
        guardian.hashed_password = await aget_password_hash(secrets.token_urlsafe(32))
        setup = await _setup_link(db, guardian)
    else:
        others = [name for _, name in (await db.execute(
            select(GuardianLink.student_id, User.full_name).join(Student, Student.id == GuardianLink.student_id)
            .join(User, User.id == Student.user_id).where(GuardianLink.guardian_id == guardian.id)
            .order_by(User.full_name))).all()]
        if (await db.execute(select(GuardianLink.id).where(
                GuardianLink.guardian_id == guardian.id, GuardianLink.student_id == student_id))).first():
            raise conflict("already_linked", f"{guardian.full_name} already sees {person.full_name}'s records.")
        if not use_existing:
            raise conflict("guardian_exists", f"This email belongs to {guardian.full_name}, guardian of {', '.join(others)}.",
                           full_name=guardian.full_name, students=others)
    link = GuardianLink(guardian_id=guardian.id, student_id=student_id, relation=relation, created_by=actor_id)
    link.audit_name = f"{guardian.full_name} of {person.full_name} ({student.student_id})"
    db.add(link)
    await db.flush()
    return link, setup


async def _link(db, link_id: int) -> tuple[GuardianLink, User]:
    row = (await db.execute(
        select(GuardianLink, User).join(User, User.id == GuardianLink.guardian_id).where(GuardianLink.id == link_id)
        .with_for_update(of=User))).first()
    if row is None:
        raise not_found("guardian")
    return row[0], row[1]


async def remove(db, link_id: int) -> None:
    """Stop a guardian seeing a student. Without any student left the account is switched off."""
    link, guardian = await _link(db, link_id)
    student, person = await _student(db, link.student_id)
    link.audit_name = f"{guardian.full_name} of {person.full_name} ({student.student_id})"
    await db.delete(link)
    await db.flush()
    if not (await db.execute(select(GuardianLink.id).where(GuardianLink.guardian_id == guardian.id).limit(1))).first():
        guardian.is_active = False
        await auth_sessions.revoke_user_sessions(db, guardian.id)


async def new_setup_link(db, link_id: int) -> SetupLink:
    """For a guardian who lost the first link or forgot the password."""
    _, guardian = await _link(db, link_id)
    await audit_log.record(db, "reset_link_issued", guardian)
    return await _setup_link(db, guardian)


async def of_student(db, student_id: int) -> list[dict[str, Any]]:
    rows = (await db.execute(
        select(GuardianLink, User).join(User, User.id == GuardianLink.guardian_id)
        .where(GuardianLink.student_id == student_id).order_by(GuardianLink.id))).all()
    return [{"id": link.id, "full_name": user.full_name, "email": user.email, "relation": link.relation,
             "added_at": link.created_at} for link, user in rows]


async def students_of(db, guardian_id: int) -> list[dict[str, Any]]:
    """The students a guardian sees. Removed students are left out."""
    rows = (await db.execute(
        select(Student, User.full_name, Faculty.name, GuardianLink)
        .join(GuardianLink, GuardianLink.student_id == Student.id).join(User, User.id == Student.user_id)
        .outerjoin(Faculty, Faculty.id == Student.faculty_id)
        .where(GuardianLink.guardian_id == guardian_id, User.is_active.is_(True)).order_by(User.full_name, Student.id))).all()
    return [{"id": s.id, "name": name, "student_number": s.student_id, "faculty_name": faculty, "semester": s.semester,
             "graduated_on": s.graduated_on, "relation": link.relation,
             "email_updates": link.email_updates if email_outbox.enabled() else None} for s, name, faculty, link in rows]


async def linked_student(db, guardian_id: int, student_id: int) -> Student:
    """The student, if this guardian may see them; otherwise the same 404 as for one that doesn't exist."""
    student = (await db.execute(
        select(Student).join(GuardianLink, GuardianLink.student_id == Student.id).join(User, User.id == Student.user_id)
        .where(GuardianLink.guardian_id == guardian_id, Student.id == student_id, User.is_active.is_(True)))).scalar_one_or_none()
    if student is None:
        raise not_found("student")
    return student


async def set_email_updates(db, guardian: User, student_id: int, on: bool) -> None:
    """Whether the guardian's evening email includes this student."""
    link = (await db.execute(select(GuardianLink).where(
        GuardianLink.guardian_id == guardian.id, GuardianLink.student_id == student_id))).scalar_one()
    student, person = await _student(db, student_id)
    link.audit_name = f"{guardian.full_name} of {person.full_name} ({student.student_id})"
    link.email_updates = on
    await db.flush()


async def class_history(db, student_id: int, *, status: Optional[str], skip: int, limit: int) -> dict[str, Any]:
    """The student's recorded classes, newest first."""
    where = [AttendanceRecord.student_id == student_id, AttendanceRecord.excluded_from_metrics.is_(False),
             ClassSession.status == SessionStatus.held,
             AttendanceRecord.status.in_([AttendanceStatus(s) for s in ([status] if status else STATUSES)])]
    joined = select(func.count(AttendanceRecord.id)).join(ClassSession, ClassSession.id == AttendanceRecord.session_id)
    total = (await db.execute(joined.where(*where))).scalar_one()
    rows = (await db.execute(
        select(AttendanceRecord.id, AttendanceRecord.status, ClassSession.session_date, ClassSession.start_time,
               ClassSession.end_time, Subject.name)
        .join(ClassSession, ClassSession.id == AttendanceRecord.session_id).join(Subject, Subject.id == ClassSession.subject_id)
        .where(*where).order_by(ClassSession.session_date.desc(), ClassSession.start_time.desc(), AttendanceRecord.id)
        .offset(skip).limit(limit))).all()
    return {"total": total, "records": [
        {"id": i, "date": day, "start_time": f"{start:%H:%M}", "end_time": f"{end:%H:%M}", "subject_name": subject,
         "status": s.value} for i, s, day, start, end, subject in rows]}


__all__ = ["RELATIONS", "STATUSES", "SetupLink", "add", "class_history", "linked_student", "new_setup_link", "of_student",
           "remove", "set_email_updates", "students_of"]
