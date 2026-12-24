"""Timetables per term (DOMAIN_RULES §9): which term a slot goes in, and copying a term's timetable."""
from __future__ import annotations

from collections import defaultdict
from datetime import time
from typing import Any, Optional

from sqlalchemy import select

from app.core.clock import app_today
from app.models import ClassSchedule, SemesterConfiguration, Teacher, User
from app.services.domain_errors import DomainError
from app.services.term_service import get_timetable_term

#: How many skipped slots a copy describes; the rest are only counted.
MAX_SKIPPED_LISTED = 50


async def writable_term(db, term_id: Optional[int], *, lock: bool = False) -> SemesterConfiguration:
    """The term new slots go into: ``term_id``, else the term in use. An ended term is refused."""
    if term_id is None:
        term = await get_timetable_term(db)
        if term is None:
            raise DomainError("no_term", "Create a term before adding classes to the timetable", http_status=400)
        term_id = term.id
    stmt = select(SemesterConfiguration).where(SemesterConfiguration.id == term_id)
    row = (await db.execute(stmt.with_for_update() if lock else stmt)).scalars().first()
    if row is None:
        raise DomainError("term_not_found", f"Term {term_id} not found", http_status=404)
    if row.end_date < app_today():
        raise DomainError("term_ended", f"{row.semester_name} has ended; classes can't be added to it", http_status=400)
    return row


class _Occupied:
    """Slots already in the target term, looked up per weekday by class, room and teacher."""

    def __init__(self) -> None:
        self._ranges: dict[tuple, list[tuple[time, time]]] = defaultdict(list)
        self._starts: set[tuple] = set()

    @staticmethod
    def _keys(s: ClassSchedule, teacher_id: Optional[int]) -> dict[str, tuple]:
        keys = {"class": ("class", s.day_of_week, s.faculty_id, s.semester)}
        room = (s.classroom or "").strip().lower()
        if room:
            keys["classroom"] = ("classroom", s.day_of_week, room)
        if teacher_id is not None:
            keys["teacher"] = ("teacher", s.day_of_week, teacher_id)
        return keys

    def add(self, s: ClassSchedule) -> None:
        for kind, key in self._keys(s, s.teacher_id).items():
            if s.is_active is not False:
                self._ranges[key].append((s.start_time, s.end_time))
            elif kind != "teacher":  # the unique constraints count inactive rows too
                self._starts.add((key, s.start_time))

    def clash(self, s: ClassSchedule, teacher_id: Optional[int]) -> Optional[str]:
        for kind, key in self._keys(s, teacher_id).items():
            if (key, s.start_time) in self._starts:
                return kind
            if any(start < s.end_time and s.start_time < end for start, end in self._ranges.get(key, ())):
                return kind
        return None


async def copy_timetable(
    db, *, from_term_id: int, to_term_id: int, faculty_id: Optional[int] = None,
    semester: Optional[int] = None, include_teachers: bool = True,
) -> dict[str, Any]:
    """Copy the active slots of one term into another. Slots that clash with something already in
    the target term are skipped and reported, so running it twice adds nothing. Teachers whose
    account is deactivated are left off. Flushes; does not commit."""
    if from_term_id == to_term_id:
        raise DomainError("same_term", "Choose two different terms", http_status=400)
    source = await db.get(SemesterConfiguration, from_term_id)
    if source is None:
        raise DomainError("term_not_found", f"Term {from_term_id} not found", http_status=404)
    target = await writable_term(db, to_term_id, lock=True)

    stmt = select(ClassSchedule).where(ClassSchedule.term_id == source.id, ClassSchedule.is_active.isnot(False))
    if faculty_id is not None:
        stmt = stmt.where(ClassSchedule.faculty_id == faculty_id)
    if semester is not None:
        stmt = stmt.where(ClassSchedule.semester == semester)
    slots = (await db.execute(stmt.order_by(ClassSchedule.id))).scalars().all()

    occupied = _Occupied()
    for row in (await db.execute(select(ClassSchedule).where(ClassSchedule.term_id == target.id))).scalars():
        occupied.add(row)
    working_teachers: set[int] = set()
    if include_teachers:
        working_teachers = set((await db.execute(
            select(Teacher.id).join(User, User.id == Teacher.user_id).where(User.is_active.isnot(False))
        )).scalars())

    copies: list[ClassSchedule] = []
    skipped: list[dict[str, Any]] = []
    without_teacher = 0
    for s in slots:
        teacher_id = s.teacher_id if s.teacher_id in working_teachers else None
        clash = occupied.clash(s, teacher_id)
        if clash is not None:
            skipped.append({"schedule_id": s.id, "clash": clash})
            continue
        without_teacher += teacher_id is None
        copies.append(ClassSchedule(
            term_id=target.id, subject_id=s.subject_id, faculty_id=s.faculty_id, teacher_id=teacher_id,
            day_of_week=s.day_of_week, start_time=s.start_time, end_time=s.end_time, semester=s.semester,
            academic_year=target.academic_year, classroom=s.classroom,
            # A typed-in name with no linked teacher is kept unless teachers are left out.
            instructor_name=s.instructor_name if include_teachers and teacher_id == s.teacher_id else None,
            is_active=True, notes=s.notes,
        ))
    db.add_all(copies)
    await db.flush()
    return {
        "from_term_id": source.id, "to_term_id": target.id, "found": len(slots), "copied": len(copies),
        "copied_without_teacher": without_teacher, "skipped": len(skipped), "skipped_slots": skipped[:MAX_SKIPPED_LISTED],
    }


__all__ = ["copy_timetable", "writable_term"]
