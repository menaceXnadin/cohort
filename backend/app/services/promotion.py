"""End-of-term promotion of one faculty (DOMAIN_RULES §3b): every class moves up a semester, the
last one graduates, and the students named as repeating stay where they are. Flushes; the caller commits.
"""
from __future__ import annotations

from datetime import timedelta
from typing import Any, Iterable, Optional

from sqlalchemy import func, or_, select

from app.core.clock import app_today
from app.models import Faculty, Student, StudentCohortPeriod, User
from app.services.class_sessions import studying_on
from app.services.cohort_history import graduate_student, move_student
from app.services.domain_errors import DomainError
from app.services.term_service import get_current_term

RECENT_DAYS = 60  # two promotions of a faculty closer than this are probably a mistake


def in_faculty(faculty_id: int) -> list:
    """Students a promotion looks at (needs ``JOIN users``): active, not graduated, and
    already studying (an applicant is enrolled before their studies start)."""
    today = app_today()
    return [Student.faculty_id == faculty_id, func.coalesce(User.is_active, True).is_(True), studying_on(today),
            or_(Student.enrolled_on.is_(None), Student.enrolled_on <= today)]


async def _faculty(db, faculty_id: int, *, lock: bool = False) -> Faculty:
    stmt = select(Faculty).where(Faculty.id == faculty_id)
    faculty = (await db.execute(stmt.with_for_update() if lock else stmt)).scalars().first()
    if faculty is None:
        raise DomainError("faculty_not_found", "Faculty not found", http_status=404)
    return faculty


async def _warnings(db, faculty_id: int) -> list[dict[str, str]]:
    today, out = app_today(), []
    term = await get_current_term(db)
    if term is not None and today < term.end_date:
        out.append({"code": "term_in_progress",
                    "message": f"{term.name} runs until {term.end_date:%d %b %Y}. From today, students would have the classes of their next semester."})
    since = today - timedelta(days=RECENT_DAYS)
    last_move = (await db.execute(select(func.max(StudentCohortPeriod.end_date)).where(
        StudentCohortPeriod.faculty_id == faculty_id, StudentCohortPeriod.reason == "promoted"))).scalar()
    graduated = (await db.execute(select(func.max(Student.graduated_on)).where(Student.faculty_id == faculty_id))).scalar()
    days = [d for d in (last_move + timedelta(days=1) if last_move else None, graduated) if d and d >= since]
    if days:
        out.append({"code": "recently_promoted", "message": f"This faculty was already promoted on {max(days):%d %b %Y}."})
    return out


async def plan(db, faculty_id: int) -> dict[str, Any]:
    """What a promotion today would do, per class. ``to_semester`` None = graduates."""
    faculty = await _faculty(db, faculty_id)
    rows = (await db.execute(
        select(Student.semester, func.count(Student.id)).join(User, User.id == Student.user_id)
        .where(*in_faculty(faculty_id)).group_by(Student.semester).order_by(Student.semester)
    )).all()
    return {
        "faculty_id": faculty.id, "faculty_name": faculty.name, "duration_semesters": faculty.duration_semesters,
        "classes": [{"semester": s, "to_semester": s + 1 if s < faculty.duration_semesters else None, "students": n}
                    for s, n in rows],
        "total_students": sum(n for _, n in rows),
        "warnings": await _warnings(db, faculty_id),
    }


async def class_students(db, faculty_id: int, semester: int, *, search: Optional[str], skip: int, limit: int) -> dict[str, Any]:
    where = [*in_faculty(faculty_id), Student.semester == semester]
    if search:
        where.append(or_(User.full_name.icontains(search, autoescape=True),
                         Student.student_id.icontains(search, autoescape=True)))
    base = select(Student.id, Student.student_id, User.full_name).join(User, User.id == Student.user_id).where(*where)
    total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    rows = (await db.execute(base.order_by(User.full_name, Student.id).offset(skip).limit(limit))).all()
    return {"total": total, "students": [{"id": i, "student_id": number, "name": name} for i, number, name in rows]}


async def promote(db, faculty_id: int, *, repeating: Iterable[int], expected_students: int,
                  accepted_warnings: Iterable[str], actor_id: int) -> dict[str, int]:
    """Promote the faculty from today. The faculty row is locked, so two requests can't both run."""
    faculty = await _faculty(db, faculty_id, lock=True)
    missing = [w for w in await _warnings(db, faculty_id) if w["code"] not in set(accepted_warnings)]
    if missing:
        raise DomainError("confirm_promotion", " ".join(w["message"] for w in missing), http_status=409,
                          details={"warnings": missing})
    students = (await db.execute(
        select(Student).join(User, User.id == Student.user_id).where(*in_faculty(faculty_id)).with_for_update(of=Student)
    )).scalars().all()
    if len(students) != expected_students:
        raise DomainError("students_changed", "The list of students changed since you opened this page. Check it again.",
                          http_status=409, details={"total_students": len(students)})
    staying = set(repeating)
    if unknown := staying - {s.id for s in students}:
        raise DomainError("unknown_students", "Some of the repeating students are not in this faculty", http_status=400,
                          details={"student_ids": sorted(unknown)[:20]})
    today, done = app_today(), {"promoted": 0, "graduated": 0, "repeating": len(staying)}
    for s in students:
        if s.id in staying:
            continue
        if s.semester >= faculty.duration_semesters:
            graduate_student(s, on=today)
            done["graduated"] += 1
        else:
            move_student(db, s, faculty_id=s.faculty_id, semester=s.semester + 1, on=today, actor_id=actor_id, reason="promoted")
            s.year = (s.semester + 1) // 2
            done["promoted"] += 1
    await db.flush()
    return done
