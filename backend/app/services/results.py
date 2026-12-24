"""Result sheets (DOMAIN_RULES §10): the only writer of ``result_sheets`` and ``student_results``.

A sheet belongs to one class (faculty + semester), subject and term. Teachers of that class fill it
in and submit it; an admin with ``manage_results`` publishes it or sends it back. Students see
published sheets only. Functions flush at most; the caller commits.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any, NamedTuple, Optional, Sequence

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from app.core.clock import app_today, utc_now
from app.models import (
    ClassSchedule, Faculty, ResultSheet, SemesterConfiguration, Student, StudentResult, Subject, SubjectRetake,
    Teacher, User,
)
from app.services.class_sessions import roster_conditions
from app.services.cohort_history import load_stays
from app.services.domain_errors import DomainError
from app.services.grading import GradingRules, get_rules, gpa, grade
from app.services.term_service import get_reporting_term, load_terms

DRAFT, SUBMITTED, PUBLISHED = "draft", "submitted", "published"
NOT_STARTED = "not_started"
STATUSES = (NOT_STARTED, DRAFT, SUBMITTED, PUBLISHED)
DEFAULT_CREDITS = 3


class ClassKey(NamedTuple):
    term_id: int
    faculty_id: int
    semester: int
    subject_id: int

    def matches(self, model: Any) -> list:
        return [getattr(model, field) == value for field, value in self._asdict().items()]


class Viewer(NamedTuple):
    """Who is asking: a teacher (``teacher_id``) or an admin, who may or may not manage results."""
    user_id: int
    teacher_id: Optional[int]
    is_admin: bool
    manages: bool


class _Class(NamedTuple):
    key: ClassKey
    term: SemesterConfiguration
    faculty: Faculty
    subject: Subject
    teachers: list[str]
    sheet: Optional[ResultSheet]

    @property
    def label(self) -> str:
        return f"{self.subject.name}, {self.faculty.name} semester {self.key.semester}, {self.term.semester_name}"

    @property
    def status(self) -> str:
        return self.sheet.status if self.sheet else NOT_STARTED


def _error(code: str, message: str, http_status: int = 409, **details: Any) -> DomainError:
    return DomainError(code, message, http_status=http_status, details=details)


async def _open_class(db, key: ClassKey, viewer: Viewer, *, lock: bool = False) -> _Class:
    """The class with its sheet, if the viewer may see it and it was taught in that term."""
    stmt = select(ResultSheet).where(*key.matches(ResultSheet)).execution_options(populate_existing=True)
    sheet = (await db.execute(stmt.with_for_update() if lock else stmt)).scalars().first()
    slots = (await db.execute(
        select(ClassSchedule.teacher_id, Teacher.name).outerjoin(Teacher, Teacher.id == ClassSchedule.teacher_id)
        .where(*key.matches(ClassSchedule), ClassSchedule.is_active.isnot(False)).distinct()
    )).all()
    if not viewer.is_admin and viewer.teacher_id not in {teacher_id for teacher_id, _ in slots if teacher_id}:
        raise _error("not_your_class", "You didn't teach this class in that term", 403)
    if not slots and sheet is None:
        raise _error("class_not_found", "This class isn't in that term's timetable", 404)
    term, faculty, subject = [await db.get(model, i) for model, i in (
        (SemesterConfiguration, key.term_id), (Faculty, key.faculty_id), (Subject, key.subject_id))]
    if term.start_date > app_today():
        raise _error("term_not_started", f"{term.semester_name} hasn't started yet")
    return _Class(key, term, faculty, subject, sorted(name for _, name in slots if name), sheet)


async def _rules_for(db, sheet: Optional[ResultSheet]) -> GradingRules:
    return GradingRules.model_validate(sheet.rules) if sheet and sheet.rules else await get_rules(db)


async def _students(db, cls: _Class) -> list[tuple[int, str, str, bool, bool]]:
    """(id, number, name, needs marks, retakes the subject) of the class as it was at the end of the term
    (or is today) and the students retaking the subject with it, plus anyone who already has marks."""
    in_class = and_(*roster_conditions(cls.key.faculty_id, cls.key.semester, min(cls.term.end_date, app_today())))
    retaking = Student.id.in_(select(SubjectRetake.student_id).where(*cls.key.matches(SubjectRetake)))
    marked = select(StudentResult.student_id).where(StudentResult.sheet_id == (cls.sheet.id if cls.sheet else None))
    rows = await db.execute(
        select(Student.id, Student.student_id, User.full_name, or_(in_class, retaking), and_(retaking, ~in_class)).join(User, User.id == Student.user_id)
        .where(or_(in_class, retaking, Student.id.in_(marked))).order_by(User.full_name, Student.id))
    return [tuple(r) for r in rows.all()]


async def _marks(db, cls: _Class) -> dict[int, StudentResult]:
    if cls.sheet is None:
        return {}
    rows = await db.execute(select(StudentResult).where(StudentResult.sheet_id == cls.sheet.id))
    return {r.student_id: r for r in rows.scalars()}


def _number(value: Optional[Decimal]) -> Optional[float]:
    return None if value is None else float(value)


async def _earlier_internal_marks(db, cls: _Class) -> dict[int, dict[str, float]]:
    """What the students retaking the subject got for the internal part last time."""
    r, s, k = StudentResult, ResultSheet, SubjectRetake
    rows = await db.execute(
        select(r.student_id, r.internal_marks, s.rules).join(s, s.id == r.sheet_id)
        .join(SemesterConfiguration, SemesterConfiguration.id == s.term_id)
        .join(k, and_(k.student_id == r.student_id, *cls.key.matches(k)))
        .where(s.subject_id == cls.key.subject_id, s.term_id != cls.key.term_id, s.status == PUBLISHED)
        .order_by(SemesterConfiguration.start_date))
    return {sid: {"marks": float(marks), "max": rules["internal_max"]} for sid, marks, rules in rows if marks is not None}


async def sheet_view(db, key: ClassKey, viewer: Viewer) -> dict[str, Any]:
    """Everything the marks screen needs. Unpublished grades are a preview."""
    cls = await _open_class(db, key, viewer)
    rules, marks = await _rules_for(db, cls.sheet), await _marks(db, cls)
    earlier = await _earlier_internal_marks(db, cls)
    students = []
    for sid, number, name, in_class, retake in await _students(db, cls):
        m = marks.get(sid)
        g = grade(rules, m.internal_marks, m.final_marks, m.final_absent) if m else None
        students.append({
            "student_id": sid, "student_number": number, "name": name, "in_class": in_class,
            "retake": retake, "earlier_internal": earlier.get(sid),
            "internal_marks": _number(m.internal_marks) if m else None,
            "final_marks": _number(m.final_marks) if m else None, "final_absent": bool(m and m.final_absent),
            "percentage": _number(g.percentage) if g else None, "letter": g.letter if g else None,
            "grade_points": _number(g.points) if g else None, "passed": g.passed if g else None,
        })
    may_write = viewer.manages or not viewer.is_admin
    return {
        **key._asdict(), "term_name": cls.term.semester_name, "faculty_name": cls.faculty.name,
        "subject_name": cls.subject.name, "subject_code": cls.subject.code, "teachers": cls.teachers,
        "status": cls.status, "note": cls.sheet.note if cls.sheet else None, "rules": rules.to_json(),
        "submitted_at": cls.sheet.submitted_at if cls.sheet else None,
        "published_at": cls.sheet.published_at if cls.sheet else None,
        "can_edit": may_write and cls.status in (NOT_STARTED, DRAFT),
        "can_publish": viewer.manages and cls.status == SUBMITTED,
        "can_return": viewer.manages and cls.status in (SUBMITTED, PUBLISHED),
        "students": students,
    }


async def save_marks(db, key: ClassKey, entries: Sequence[Any], viewer: Viewer) -> None:
    """Save the given students' marks. All or nothing: any invalid entry refuses the request."""
    cls = await _open_class(db, key, viewer, lock=True)
    if cls.sheet is None:
        try:
            async with db.begin_nested():
                sheet = ResultSheet(**key._asdict(), status=DRAFT)
                sheet.audit_name = cls.label
                db.add(sheet)
        except IntegrityError:  # somebody else started it at the same moment
            pass
        cls = await _open_class(db, key, viewer, lock=True)
    if cls.status != DRAFT:
        raise _error("sheet_locked", "These marks were already submitted. Ask for them to be sent back to change them.")

    rules, marks = await _rules_for(db, cls.sheet), await _marks(db, cls)
    known = {sid: (number, name) for sid, number, name, *_ in await _students(db, cls)}
    errors, seen = [], set()
    for e in entries:
        problem = None
        if e.student_id in seen:
            problem = "is listed twice"
        elif e.student_id not in known:
            problem = "isn't in this class"
        elif e.internal_marks is not None and e.internal_marks > rules.internal_max:
            problem = f"internal marks can't be above {rules.internal_max}"
        elif e.final_marks is not None and e.final_marks > rules.final_max:
            problem = f"final marks can't be above {rules.final_max}"
        elif e.final_marks is not None and e.final_absent:
            problem = "can't have final marks and be absent"
        seen.add(e.student_id)
        if problem:
            errors.append({"student_id": e.student_id, "message": problem})
    if errors:
        first = errors[0]
        who = known.get(first["student_id"], (None, f"Student {first['student_id']}"))[1]
        raise _error("invalid_entries", f"{who}: {first['message']}", 400, errors=errors)

    for e in entries:
        row = marks.get(e.student_id)
        values = {"internal_marks": e.internal_marks, "final_marks": e.final_marks, "final_absent": e.final_absent}
        if row is None:
            if e.internal_marks is None and e.final_marks is None and not e.final_absent:
                continue
            row = StudentResult(sheet_id=cls.sheet.id, student_id=e.student_id)
            db.add(row)
        elif all(getattr(row, field) == value for field, value in values.items()):
            continue
        number, name = known[e.student_id]
        row.audit_name = f"{name} ({number}) in {cls.label}"
        for field, value in values.items():
            setattr(row, field, value)
        row.updated_by = viewer.user_id
    await db.flush()


async def _checked_grades(db, cls: _Class, rules: GradingRules) -> list[tuple[StudentResult, Any]]:
    """Every row with its grade. Refused while a student of the class has no complete marks, or
    marks are above a maximum that was lowered since they were entered."""
    marks = await _marks(db, cls)
    graded, missing, too_high = [], [], []
    for sid, _, name, in_class, _ in await _students(db, cls):
        m = marks.get(sid)
        g = grade(rules, m.internal_marks, m.final_marks, m.final_absent) if m else None
        if g is None:
            if in_class:
                missing.append(name)
        elif m.internal_marks > rules.internal_max or (m.final_marks or 0) > rules.final_max:
            too_high.append(name)
        else:
            graded.append((m, g))
    for names, code, text in ((missing, "marks_missing", "Marks are missing for"),
                              (too_high, "marks_too_high", "Marks are above the current maximum for")):
        if names:
            more = f" and {len(names) - 3} more" if len(names) > 3 else ""
            raise _error(code, f"{text} {', '.join(names[:3])}{more}.", count=len(names))
    if not graded:
        raise _error("no_students", "This class has no students to grade.")
    return graded


async def submit(db, key: ClassKey, viewer: Viewer) -> None:
    cls = await _open_class(db, key, viewer, lock=True)
    if cls.status == NOT_STARTED:
        raise _error("marks_missing", "Enter the marks first.")
    if cls.status != DRAFT:
        raise _error("sheet_locked", "These marks were already submitted.")
    await _checked_grades(db, cls, await _rules_for(db, cls.sheet))
    cls.sheet.audit_name = cls.label
    cls.sheet.status, cls.sheet.note = SUBMITTED, None
    cls.sheet.submitted_by, cls.sheet.submitted_at = viewer.user_id, utc_now()
    await db.flush()


async def publish(db, key: ClassKey, viewer: Viewer) -> None:
    """Fix the grades and show them to the students."""
    cls = await _open_class(db, key, viewer, lock=True)
    if cls.status != SUBMITTED:
        raise _error("not_submitted", "Only submitted marks can be published.")
    rules = await _rules_for(db, cls.sheet)
    for row, g in await _checked_grades(db, cls, rules):
        row.percentage, row.letter, row.grade_points, row.passed = g
    sheet = cls.sheet
    sheet.audit_name = cls.label
    sheet.rules = sheet.rules or rules.to_json()
    if sheet.credits is None:
        sheet.credits = DEFAULT_CREDITS if cls.subject.credits is None else cls.subject.credits
    sheet.status, sheet.published_by, sheet.published_at = PUBLISHED, viewer.user_id, utc_now()
    await db.flush()


async def send_back(db, key: ClassKey, reason: str, viewer: Viewer) -> None:
    """Reopen a submitted or published sheet. Published results disappear until published again;
    the sheet keeps the rules it was first published with."""
    cls = await _open_class(db, key, viewer, lock=True)
    if cls.status not in (SUBMITTED, PUBLISHED):
        raise _error("not_submitted", "These marks are already open for changes.")
    cls.sheet.audit_name = cls.label
    cls.sheet.status, cls.sheet.note = DRAFT, reason
    await db.flush()


async def list_classes(db, viewer: Viewer, *, term_id: Optional[int], faculty_id: Optional[int], semester: Optional[int],
                       status: Optional[str], skip: int, limit: int) -> dict[str, Any]:
    """Classes of a term (default: current, else the last one) with the state of their sheet."""
    today = app_today()
    terms = [t for t in reversed(await load_terms(db)) if t.start_date <= today]
    if term_id is None:
        term = await get_reporting_term(db)
        term_id = term.id if term else None
    c, s = ClassSchedule, ResultSheet
    where = [c.term_id == term_id, or_(c.is_active.isnot(False), s.id.isnot(None))]
    if faculty_id is not None:
        where.append(c.faculty_id == faculty_id)
    if semester is not None:
        where.append(c.semester == semester)
    if status is not None:
        where.append(func.coalesce(s.status, NOT_STARTED) == status)
    if not viewer.is_admin:
        mine = aliased(ClassSchedule)
        where.append(select(mine.id).where(
            mine.term_id == c.term_id, mine.faculty_id == c.faculty_id, mine.semester == c.semester,
            mine.subject_id == c.subject_id, mine.teacher_id == viewer.teacher_id, mine.is_active.isnot(False)).exists())
    entered = select(func.count(StudentResult.id)).where(StudentResult.sheet_id == s.id).correlate(s).scalar_subquery()
    base = (
        select(c.term_id, c.faculty_id, c.semester, c.subject_id, Faculty.name.label("faculty_name"),
               Subject.name.label("subject_name"), Subject.code.label("subject_code"),
               func.coalesce(s.status, NOT_STARTED).label("status"), s.note, entered.label("students_entered"),
               func.array_remove(func.array_agg(Teacher.name.distinct()), None).label("teachers"))
        .join(Faculty, Faculty.id == c.faculty_id).join(Subject, Subject.id == c.subject_id)
        .outerjoin(Teacher, Teacher.id == c.teacher_id)
        .outerjoin(s, and_(s.term_id == c.term_id, s.faculty_id == c.faculty_id, s.semester == c.semester,
                           s.subject_id == c.subject_id))
        .where(*where).group_by(c.term_id, c.faculty_id, c.semester, c.subject_id, Faculty.id, Subject.id, s.id)
    )
    total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    rows = (await db.execute(base.order_by(Faculty.name, c.semester, Subject.name, c.subject_id, c.faculty_id)
                             .offset(skip).limit(limit))).mappings().all()
    return {"term_id": term_id, "terms": [{"id": t.id, "name": t.name} for t in terms], "total": total,
            "classes": [dict(r) for r in rows]}


def _best(attempts: list) -> Any:
    """The attempt that counts: the most points, the later one when equal (``attempts``: oldest first)."""
    return max(reversed(attempts), key=lambda a: a[0].grade_points)


async def student_record(db, student: Student) -> dict[str, Any]:
    """Published results, newest term first, with a GPA per term and the CGPA.

    A term's GPA covers everything sat in it, retakes included. ``unpublished_subjects`` counts the
    student's subjects of that term still to come, so its GPA is provisional until 0. The CGPA and
    the credits use the best attempt at each subject (``counted``)."""
    r, s, k = StudentResult, ResultSheet, SubjectRetake
    rows = (await db.execute(
        select(r, s, Subject.name, Subject.code, Faculty.name, SemesterConfiguration, k.id)
        .join(s, s.id == r.sheet_id).join(Subject, Subject.id == s.subject_id).join(Faculty, Faculty.id == s.faculty_id)
        .join(SemesterConfiguration, SemesterConfiguration.id == s.term_id)
        .outerjoin(k, and_(k.student_id == r.student_id, k.term_id == s.term_id, k.subject_id == s.subject_id,
                           k.faculty_id == s.faculty_id, k.semester == s.semester))
        .where(r.student_id == student.id, s.status == PUBLISHED, r.letter.isnot(None))
        .order_by(SemesterConfiguration.start_date, s.semester, Subject.name)
    )).all()

    attempts: dict[int, list] = defaultdict(list)
    own: dict[int, dict[tuple, list]] = defaultdict(dict)  # term -> own class -> rows
    retaken: dict[int, list] = defaultdict(list)
    for row in rows:
        sheet = row[1]
        attempts[sheet.subject_id].append(row)
        if row[6] is None:
            own[sheet.term_id].setdefault((sheet.faculty_id, sheet.semester, row[4]), []).append(row)
        else:
            retaken[sheet.term_id].append(row)
    best = {id(_best(tries)[0]) for tries in attempts.values()}

    today = app_today()
    stays = (await load_stays(db, [student], Student.id == student.id, start=date.min, end=today))[student.id] if retaken else []
    out = []
    for term_id, term in {row[1].term_id: row[5] for row in reversed(rows)}.items():
        classes = own[term_id]
        if not classes:  # only retakes are published so far
            day = min(term.end_date, today)
            stay = next((x for x in stays if x.covers(day)), None)
            sheet, name = retaken[term_id][0][1], retaken[term_id][0][4]
            if stay is not None:
                name = (await db.get(Faculty, stay.faculty_id)).name
                classes = {(stay.faculty_id, stay.semester, name): []}
            else:
                classes = {(None, sheet.semester, name): []}
        for i, ((faculty_id, semester, faculty_name), items) in enumerate(classes.items()):
            waiting = 0
            if faculty_id is not None:
                published = select(s.subject_id).where(s.term_id == term_id, s.faculty_id == faculty_id,
                                                       s.semester == semester, s.status == PUBLISHED)
                waiting = (await db.execute(select(func.count(ClassSchedule.subject_id.distinct())).where(
                    ClassSchedule.term_id == term_id, ClassSchedule.faculty_id == faculty_id,
                    ClassSchedule.semester == semester, ClassSchedule.is_active.isnot(False),
                    ClassSchedule.subject_id.notin_(published)))).scalar_one()
            if i == 0:  # retakes count towards the class the student was in
                items = items + retaken[term_id]
                waiting += (await db.execute(select(func.count(k.id)).where(
                    k.student_id == student.id, k.term_id == term_id,
                    ~select(s.id).where(s.term_id == k.term_id, s.faculty_id == k.faculty_id, s.semester == k.semester,
                                        s.subject_id == k.subject_id, s.status == PUBLISHED).exists()))).scalar_one()
            out.append({
                "term_id": term_id, "term_name": term.semester_name, "faculty_name": faculty_name, "semester": semester,
                "gpa": _number(gpa((row[0].grade_points, row[1].credits) for row in items)),
                "credits": sum(row[1].credits for row in items),
                "credits_earned": sum(row[1].credits for row in items if row[0].passed),
                "unpublished_subjects": waiting,
                "subjects": [{
                    "subject_id": sheet.subject_id, "subject_name": name, "subject_code": code, "credits": sheet.credits,
                    "internal_marks": _number(m.internal_marks), "internal_max": sheet.rules["internal_max"],
                    "final_marks": _number(m.final_marks), "final_max": sheet.rules["final_max"],
                    "final_absent": m.final_absent, "percentage": _number(m.percentage), "letter": m.letter,
                    "grade_points": _number(m.grade_points), "passed": m.passed,
                    "retake": retake_id is not None, "counted": id(m) in best,
                } for m, sheet, name, code, _, _, retake_id in items],
            })
    counted = [(row[0], row[1]) for row in rows if id(row[0]) in best]
    return {
        "terms": out,
        "cgpa": _number(gpa((m.grade_points, sheet.credits) for m, sheet in counted)),
        "credits": sum(sheet.credits for _, sheet in counted),
        "credits_earned": sum(sheet.credits for m, sheet in counted if m.passed),
        "subjects_to_pass": sum(1 for m, _ in counted if not m.passed),
    }


async def transcript(db, student: Student) -> dict[str, Any]:
    """The record of ``student_record`` with who it belongs to."""
    faculty = await db.get(Faculty, student.faculty_id) if student.faculty_id else None
    user = await db.get(User, student.user_id)
    return {
        "student": {
            "id": student.id, "name": user.full_name, "student_number": student.student_id,
            "faculty_name": faculty.name if faculty else None, "semester": student.semester,
            "enrolled_on": student.enrolled_on, "graduated_on": student.graduated_on,
        },
        "issued_on": app_today(), **await student_record(db, student),
    }


__all__ = ["ClassKey", "STATUSES", "Viewer", "list_classes", "publish", "save_marks", "send_back", "sheet_view",
           "student_record", "submit", "transcript"]
