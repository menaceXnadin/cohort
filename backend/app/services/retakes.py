"""Retakes (DOMAIN_RULES §10a): who still has to pass a subject, and which class they sit it with.

The only writer of ``subject_retakes``. Functions flush at most; the caller commits.
"""
from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from app.core.clock import app_today
from app.models import (
    ClassSchedule, Faculty, ResultSheet, SemesterConfiguration, Student, StudentResult, Subject, SubjectRetake, User,
)
from app.services.domain_errors import DomainError, not_found
from app.services.results import DRAFT, PUBLISHED, ClassKey


def _same_class(a: Any, b: Any) -> list:
    return [getattr(a, field) == getattr(b, field) for field in ClassKey._fields]


def _open_retake():
    """A retake whose class has no published results yet."""
    published = select(ResultSheet.id).where(*_same_class(ResultSheet, SubjectRetake), ResultSheet.status == PUBLISHED)
    return ~published.exists()


def _unpassed():
    """The latest published result per student and subject, of subjects the student never passed."""
    r, s = StudentResult, ResultSheet
    r2, s2 = aliased(StudentResult), aliased(ResultSheet)
    passed = select(r2.id).join(s2, s2.id == r2.sheet_id).where(
        r2.student_id == r.student_id, s2.subject_id == s.subject_id, s2.status == PUBLISHED, r2.passed.is_(True))
    return (
        select(r.student_id, s.subject_id, s.faculty_id, r.letter, SemesterConfiguration.semester_name.label("term_name"))
        .join(s, s.id == r.sheet_id).join(SemesterConfiguration, SemesterConfiguration.id == s.term_id)
        .where(s.status == PUBLISHED, r.passed.is_(False), ~passed.exists())
        .distinct(r.student_id, s.subject_id)
        .order_by(r.student_id, s.subject_id, SemesterConfiguration.start_date.desc())
    )


async def list_unpassed(db, *, faculty_id: Optional[int], registered: Optional[bool], search: str, skip: int,
                        limit: int) -> dict[str, Any]:
    """Subjects students still have to pass, with the retake they are registered for, if any."""
    failed = _unpassed().subquery()
    k = SubjectRetake
    open_retake = and_(k.student_id == failed.c.student_id, k.subject_id == failed.c.subject_id, _open_retake())
    has_retake = select(k.id).where(open_retake).exists()
    where = []
    if faculty_id is not None:
        where.append(failed.c.faculty_id == faculty_id)
    if registered is not None:
        where.append(has_retake if registered else ~has_retake)
    if search:
        where.append(or_(User.full_name.icontains(search, autoescape=True), Student.student_id.icontains(search, autoescape=True)))
    base = (
        select(failed.c.student_id, Student.student_id.label("student_number"), User.full_name.label("name"),
               failed.c.subject_id, Subject.name.label("subject_name"), Subject.code.label("subject_code"),
               failed.c.letter, failed.c.term_name)
        .join(Student, Student.id == failed.c.student_id).join(User, User.id == Student.user_id)
        .join(Subject, Subject.id == failed.c.subject_id).where(*where)
    )
    total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    rows = (await db.execute(base.order_by(User.full_name, failed.c.student_id, Subject.name)
                             .offset(skip).limit(limit))).mappings().all()
    items = [{**r, "retake": None} for r in rows]
    if items:
        found = await registrations(db, k.student_id.in_({i["student_id"] for i in items}))  # at most one page
        by_key = {(f["student_id"], f["subject_id"]): f for f in found}
        for item in items:
            item["retake"] = by_key.get((item["student_id"], item["subject_id"]))
    return {"total": total, "items": items}


async def registrations(db, *where: Any) -> list[dict[str, Any]]:
    """Retakes that have no published result yet."""
    k = SubjectRetake
    rows = await db.execute(
        select(k.id, k.student_id, k.subject_id, k.term_id, k.faculty_id, k.semester, Subject.name.label("subject_name"),
               Faculty.name.label("faculty_name"), SemesterConfiguration.semester_name.label("term_name"))
        .join(Subject, Subject.id == k.subject_id).join(Faculty, Faculty.id == k.faculty_id)
        .join(SemesterConfiguration, SemesterConfiguration.id == k.term_id)
        .where(_open_retake(), *where).order_by(SemesterConfiguration.start_date, k.id))
    return [dict(r) for r in rows.mappings()]


async def classes_for(db, subject_id: int) -> list[dict[str, Any]]:
    """Classes that have the subject in the timetable of a term that hasn't ended."""
    c, t = ClassSchedule, SemesterConfiguration
    rows = await db.execute(
        select(c.term_id, c.faculty_id, c.semester, c.subject_id, t.semester_name.label("term_name"),
               Faculty.name.label("faculty_name"), t.start_date)
        .join(t, t.id == c.term_id).join(Faculty, Faculty.id == c.faculty_id)
        .where(c.subject_id == subject_id, c.is_active.isnot(False), t.is_active.isnot(False), t.end_date >= app_today())
        .distinct().order_by(t.start_date, Faculty.name, c.semester))
    return [{k: v for k, v in r.items() if k != "start_date"} for r in rows.mappings()]


async def _sheet(db, key: Any) -> Optional[ResultSheet]:
    where = [getattr(ResultSheet, field) == getattr(key, field) for field in ClassKey._fields]
    return (await db.execute(select(ResultSheet).where(*where).with_for_update())).scalars().first()


async def register(db, student_id: int, key: ClassKey, *, actor_id: int) -> SubjectRetake:
    student = await db.get(Student, student_id)
    if student is None:
        raise not_found("student")
    unpassed = _unpassed().subquery()
    still_open = await db.execute(select(unpassed.c.subject_id).where(
        unpassed.c.student_id == student_id, unpassed.c.subject_id == key.subject_id))
    if still_open.first() is None:
        raise DomainError("retake_not_needed", "Only a subject the student failed and hasn't passed since can be retaken.",
                          http_status=409)
    chosen = next((c for c in await classes_for(db, key.subject_id)
                   if (c["term_id"], c["faculty_id"], c["semester"]) == key[:3]), None)
    if chosen is None:
        raise DomainError("class_not_found", "That class doesn't have this subject in a current or upcoming term.",
                          http_status=404)
    term = await db.get(SemesterConfiguration, key.term_id)
    if (term.start_date <= app_today() and student.graduated_on is None
            and (student.faculty_id, student.semester) == (key.faculty_id, key.semester)):
        raise DomainError("already_in_class", "The student is in this class already, so they are graded with it anyway.",
                          http_status=409)
    sheet = await _sheet(db, key)
    if sheet is not None and sheet.status != DRAFT:
        raise DomainError("sheet_locked", "The marks of this class were already submitted.", http_status=409)
    subject = await db.get(Subject, key.subject_id)
    retake = SubjectRetake(student_id=student_id, **key._asdict(), created_by=actor_id)
    retake.audit_name = (f"{subject.name} for {student.name} ({student.student_id}) with {chosen['faculty_name']} "
                         f"semester {key.semester}, {chosen['term_name']}")
    try:
        async with db.begin_nested():
            db.add(retake)
    except IntegrityError:
        raise DomainError("already_registered", "The student is already registered to retake this subject in that term.",
                          http_status=409)
    return retake


async def cancel(db, retake_id: int) -> None:
    retake = await db.get(SubjectRetake, retake_id)
    if retake is None:
        raise not_found("retake")
    sheet = await _sheet(db, retake)
    if sheet is not None:
        row = (await db.execute(select(StudentResult).where(
            StudentResult.sheet_id == sheet.id, StudentResult.student_id == retake.student_id))).scalars().first()
        if sheet.status != DRAFT or (row and (row.internal_marks is not None or row.final_marks is not None or row.final_absent)):
            raise DomainError("has_marks", "Marks were already entered for this retake, so it can't be cancelled.",
                              http_status=409)
        if row:
            await db.delete(row)
    student, subject = await db.get(Student, retake.student_id), await db.get(Subject, retake.subject_id)
    retake.audit_name = f"{subject.name} for {student.name} ({student.student_id})"
    await db.delete(retake)
    await db.flush()


__all__ = ["cancel", "classes_for", "list_unpassed", "register", "registrations"]
