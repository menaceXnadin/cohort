"""Moving students between classes (faculty + semester) without losing the class they leave.

``students`` holds the current class; ``student_cohort_periods`` holds the finished ones. Class
lists for a date use both (``class_sessions.roster_conditions``), so a register from last month
still shows the students who were in the class then. Functions flush at most; the caller commits.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any, NamedTuple, Optional, Sequence

from sqlalchemy import func, select, update

from app.models import Faculty, Student, StudentCohortPeriod, User
from app.services.class_sessions import enrollment_start_for


class Stay(NamedTuple):
    """Time in one class. ``start=None``: since ever; ``end=None``: still there."""
    faculty_id: int
    semester: int
    start: Optional[date]
    end: Optional[date]

    def covers(self, d: date) -> bool:
        return (self.start is None or self.start <= d) and (self.end is None or d <= self.end)


def _latest(*days: Optional[date]) -> Optional[date]:
    return max((d for d in days if d is not None), default=None)


def current_start(student: Any) -> Optional[date]:
    """First day in the current class: ``max(enrollment start, cohort_since)``."""
    return _latest(enrollment_start_for(student.enrolled_on, student.created_at), student.cohort_since)


def move_student(db, student: Student, *, faculty_id: Optional[int], semester: int, on: date,
                 actor_id: Optional[int], reason: str = "moved") -> None:
    """Put the student in another class from ``on``; the day before is the last one in the old class.
    Nothing is remembered for a class the student hadn't spent a full day in."""
    start, last_day = current_start(student), on - timedelta(days=1)
    if student.graduated_on is not None:  # coming back: the old class ended at graduation
        last_day = min(last_day, student.graduated_on - timedelta(days=1))
    if student.faculty_id is not None and start is not None and start <= last_day:
        db.add(StudentCohortPeriod(student_id=student.id, faculty_id=student.faculty_id, semester=student.semester,
                                   start_date=start, end_date=last_day, reason=reason, changed_by=actor_id))
    student.faculty_id = faculty_id
    student.semester = semester
    student.cohort_since = on
    student.graduated_on = None


def graduate_student(student: Student, *, on: date) -> None:
    """Off every class list from ``on``. The login, the records and the last class stay."""
    student.graduated_on = on


async def move_first_start(db, student_id: int, enrolled_on: date) -> None:
    """Keep the first remembered class starting on the enrolment date when that date is corrected."""
    first = select(func.min(StudentCohortPeriod.start_date)).where(
        StudentCohortPeriod.student_id == student_id).scalar_subquery()
    await db.execute(
        update(StudentCohortPeriod)
        .where(StudentCohortPeriod.student_id == student_id, StudentCohortPeriod.start_date == first,
               StudentCohortPeriod.end_date >= enrolled_on)
        .values(start_date=enrolled_on)
        .execution_options(synchronize_session=False)
    )


async def load_stays(db, students: Sequence[Any], *scope: Any, start: date, end: date) -> dict[int, list[Stay]]:
    """Every class each student was in between ``start`` and ``end``, oldest first.

    ``students`` need ``id, faculty_id, semester, enrolled_on, cohort_since, created_at, graduated_on``; ``scope`` are
    the WHERE conditions on ``students`` that selected them (no id list travels to the database)."""
    enrolled = {s.id: enrollment_start_for(s.enrolled_on, s.created_at) for s in students}
    stays: dict[int, list[Stay]] = defaultdict(list)
    rows = await db.execute(
        select(StudentCohortPeriod.student_id, StudentCohortPeriod.faculty_id, StudentCohortPeriod.semester,
               StudentCohortPeriod.start_date, StudentCohortPeriod.end_date)
        .join(Student, Student.id == StudentCohortPeriod.student_id)
        .where(*scope, StudentCohortPeriod.start_date <= end, StudentCohortPeriod.end_date >= start)
        .order_by(StudentCohortPeriod.student_id, StudentCohortPeriod.start_date)
    )
    for sid, faculty_id, semester, first, last in rows.all():
        if sid in enrolled:
            stays[sid].append(Stay(faculty_id, semester, _latest(first, enrolled[sid]), last))
    for s in students:
        if s.faculty_id is not None:
            last = s.graduated_on - timedelta(days=1) if s.graduated_on else None
            stays[s.id].append(Stay(s.faculty_id, s.semester, current_start(s), last))
    return stays


async def history(db, student: Student) -> list[dict[str, Any]]:
    """Current class first, then the earlier ones, newest first."""
    rows = (await db.execute(
        select(StudentCohortPeriod, Faculty.name, User.full_name)
        .join(Faculty, Faculty.id == StudentCohortPeriod.faculty_id)
        .outerjoin(User, User.id == StudentCohortPeriod.changed_by)
        .where(StudentCohortPeriod.student_id == student.id)
        .order_by(StudentCohortPeriod.start_date.desc())
    )).all()
    name = (await db.execute(select(Faculty.name).where(Faculty.id == student.faculty_id))).scalar()
    start = current_start(student)
    return [{
        "faculty_id": student.faculty_id, "faculty_name": name, "semester": student.semester,
        "start_date": start.isoformat() if start else None,
        "end_date": (student.graduated_on - timedelta(days=1)).isoformat() if student.graduated_on else None,
        "reason": "graduated" if student.graduated_on else None, "changed_by": None,
    }] + [{
        "faculty_id": p.faculty_id, "faculty_name": faculty, "semester": p.semester,
        "start_date": p.start_date.isoformat(), "end_date": p.end_date.isoformat(),
        "reason": p.reason, "changed_by": who,
    } for p, faculty, who in rows]
