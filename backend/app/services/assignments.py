"""Assignments (DOMAIN_RULES §12): the only writer of ``assignments``, what students hand in, and the marks.

A teacher sets work for one class with a due time; students hand in a text and files; the teacher
marks it. Who may see and change a class is in ``class_content``. Handing in, marking and changing
an assignment lock its row, so a mark always belongs to the work the teacher saw. Functions flush;
the caller commits, and deletes the returned files only after the commit.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, NamedTuple, Optional, Sequence

from sqlalchemy import and_, func, or_, select

from app.core.clock import app_now, app_today, get_app_tz, to_app_tz
from app.core.config import settings
from app.core.sql_utils import in_ids
from app.models import (
    Assignment, AssignmentMark, AssignmentSubmission, EnhancedNotification, NotificationPriority, NotificationScope,
    NotificationType, SemesterConfiguration, Student, Subject, SubjectRetake, SubmissionFile, User,
)
from app.services import class_content
from app.services.class_content import OpenClass, class_of, clean_title, editable_class, error, in_class, may_open, open_class
from app.services.class_sessions import roster_conditions
from app.services.results import ClassKey, Viewer

FOLDER = "assignments"  # in UPLOAD_DIR
MAX_PER_CLASS = 100
MAX_FILES = 5
MAX_TEXT = 20_000
MAX_MARKS = 1000


class Terms(NamedTuple):
    """What a teacher decides about an assignment."""
    title: Optional[str]
    instructions: Optional[str]
    due_at: datetime
    allow_late: bool
    max_marks: Optional[Decimal]


def _text(value: Optional[str]) -> Optional[str]:
    return (value or "").strip() or None


def _iso(moment: datetime) -> str:
    return to_app_tz(moment).isoformat()


def _number(value: Optional[Decimal]) -> Optional[float]:
    return None if value is None else float(value)


def _deadline(assignment: Assignment) -> datetime:
    """The due minute itself still counts."""
    return assignment.due_at + timedelta(minutes=1)


def _is_late(assignment: Assignment, submitted_at: datetime) -> bool:
    return submitted_at >= _deadline(assignment)


async def _find(db, assignment_id: int, *, lock: bool = False) -> Assignment:
    stmt = select(Assignment).where(Assignment.id == assignment_id).execution_options(populate_existing=True)
    assignment = (await db.execute(stmt.with_for_update() if lock else stmt)).scalars().first()
    if assignment is None:
        raise error("assignment_not_found", "This assignment no longer exists", 404)
    return assignment


# ---------------------------------------------------------------------------- setting work


def _checked(terms: Terms, term: SemesterConfiguration, old_due: Optional[datetime] = None) -> dict[str, Any]:
    due = terms.due_at.replace(second=0, microsecond=0)
    due = due.replace(tzinfo=get_app_tz()) if due.tzinfo is None else to_app_tz(due)
    if old_due is None or due != old_due:
        if due <= app_now():
            raise error("due_in_the_past", "The due time must be in the future", 422)
        if not term.start_date <= due.date() <= term.end_date:
            raise error("due_outside_term", f"The due date must be within {term.semester_name} "
                        f"({term.start_date:%d %b %Y} to {term.end_date:%d %b %Y})", 422)
    marks = terms.max_marks
    if marks is not None and not 0 < marks <= MAX_MARKS:
        raise error("invalid_max_marks", f"Full marks must be more than 0 and at most {MAX_MARKS}", 422)
    return {"title": clean_title(terms.title), "instructions": _text(terms.instructions), "due_at": due,
            "allow_late": terms.allow_late, "max_marks": marks}


async def check_can_add(db, key: ClassKey, viewer: Viewer, terms: Terms) -> OpenClass:
    """Refuse before a file is stored."""
    cls = await editable_class(db, key, viewer, Assignment)
    _checked(terms, cls.term)
    count = (await db.execute(select(func.count(Assignment.id)).where(*key.matches(Assignment)))).scalar_one()
    if count >= MAX_PER_CLASS:
        raise error("too_many_assignments", f"A class can have at most {MAX_PER_CLASS} assignments")
    return cls


async def add(db, cls: OpenClass, actor: User, terms: Terms, file: Optional[dict[str, Any]]) -> Assignment:
    """Set the work and tell the class. Call ``check_can_add`` first."""
    assignment = Assignment(**cls.key._asdict(), **_checked(terms, cls.term), created_by=actor.id, **(file or {}))
    db.add(assignment)
    await db.flush()
    if cls.visible_from is None:
        await _tell_class(db, assignment, actor, f"New assignment in {cls.subject.name}",
                          f"{assignment.title}. Due {_spoken(assignment.due_at)}.")
    return assignment


async def change(db, assignment_id: int, viewer: Viewer, actor: User, terms: Terms) -> None:
    assignment = await _find(db, assignment_id, lock=True)
    cls = await editable_class(db, class_of(assignment), viewer, Assignment)
    old_due = assignment.due_at
    new = _checked(terms, cls.term, old_due)
    if new["max_marks"] != assignment.max_marks:
        highest, marked = (await db.execute(select(func.max(AssignmentMark.marks), func.count(AssignmentMark.id))
                                            .where(AssignmentMark.assignment_id == assignment_id))).one()
        if marked and (new["max_marks"] is None or assignment.max_marks is None or (highest or 0) > new["max_marks"]):
            raise error("already_marked", "Some work is already marked, and those marks wouldn't fit. Take the marks back first")
    for name, value in new.items():
        setattr(assignment, name, value)
    await db.flush()
    if new["due_at"] != old_due and cls.visible_from is None:
        await _tell_class(db, assignment, actor, f"New due date in {cls.subject.name}",
                          f"{assignment.title} is now due {_spoken(new['due_at'])}.")


async def remove(db, assignment_id: int, viewer: Viewer) -> Optional[str]:
    """Delete an assignment nobody has handed in or got marks for; returns its stored file."""
    assignment = await _find(db, assignment_id, lock=True)
    await editable_class(db, class_of(assignment), viewer, Assignment)
    for model in (AssignmentSubmission, AssignmentMark):
        if (await db.execute(select(model.id).where(model.assignment_id == assignment_id).limit(1))).first():
            raise error("has_submissions", "Students have already handed in work or got marks, so this assignment can't be deleted")
    await db.delete(assignment)
    return assignment.stored_name


# ---------------------------------------------------------------------------- telling students


def _spoken(moment: datetime) -> str:
    local = to_app_tz(moment)
    return f"{local:%A}, {local.day} {local:%B} at {local:%H:%M}"


def _notice(actor: User, title: str, message: str, **target: Any) -> EnhancedNotification:
    return EnhancedNotification(title=title, message=message, type=NotificationType.info, priority=NotificationPriority.medium,
                                sender_id=actor.id, sender_name=actor.full_name or actor.email,
                                action_url="/student/assignments", is_active=True, **target)


async def _tell_class(db, a: Assignment, actor: User, title: str, message: str) -> None:
    """One notification for the class, and one for each student retaking the subject with it."""
    db.add(_notice(actor, title, message, scope=NotificationScope.faculty_specific, target_faculty_id=a.faculty_id,
                   target_semester=a.semester))
    retaking = await db.execute(select(Student.user_id).join(SubjectRetake, SubjectRetake.student_id == Student.id)
                                .where(*class_of(a).matches(SubjectRetake)))
    for user_id in retaking.scalars():
        db.add(_notice(actor, title, message, scope=NotificationScope.individual, target_user_id=user_id))
    await db.flush()


# ---------------------------------------------------------------------------- staff views


def _view(a: Assignment) -> dict[str, Any]:
    return {"id": a.id, "title": a.title, "instructions": a.instructions, "due_at": _iso(a.due_at),
            "is_past_due": app_now() >= _deadline(a), "allow_late": a.allow_late, "max_marks": _number(a.max_marks),
            "file_name": a.file_name, "size_bytes": a.size_bytes}


def _mark_view(mark: Optional[AssignmentMark]) -> Optional[dict[str, Any]]:
    return mark and {"marks": _number(mark.marks), "feedback": mark.feedback, "marked_at": _iso(mark.marked_at)}


async def list_classes(db, viewer: Viewer, **filters: Any) -> dict[str, Any]:
    """Classes of a term with how many assignments they have."""
    return await class_content.list_classes(db, viewer, Assignment, label="assignments", **filters)


def _members(cls: OpenClass) -> Any:
    """The class as it was at the end of the term (or is today) and the students retaking the subject with it."""
    return or_(and_(*roster_conditions(cls.key.faculty_id, cls.key.semester, min(cls.term.end_date, app_today()))),
               Student.id.in_(select(SubjectRetake.student_id).where(*cls.key.matches(SubjectRetake))))


async def class_view(db, key: ClassKey, viewer: Viewer) -> dict[str, Any]:
    """A class with its assignments, the latest due date first, and how far each one is."""
    cls = await open_class(db, key, viewer, Assignment)
    s, m = AssignmentSubmission, AssignmentMark
    handed_in = select(func.count(s.id)).where(s.assignment_id == Assignment.id).correlate(Assignment).scalar_subquery()
    marked = select(func.count(m.id)).where(m.assignment_id == Assignment.id).correlate(Assignment).scalar_subquery()
    to_mark = select(func.count(s.id)).where(
        s.assignment_id == Assignment.id,
        ~select(m.id).where(m.assignment_id == s.assignment_id, m.student_id == s.student_id).exists(),
    ).correlate(Assignment).scalar_subquery()
    rows = (await db.execute(select(Assignment, handed_in, marked, to_mark).where(*key.matches(Assignment))
                             .order_by(Assignment.due_at.desc(), Assignment.id.desc()))).all()
    students = (await db.execute(select(func.count(Student.id)).join(User, User.id == Student.user_id)
                                 .where(_members(cls)))).scalar_one()
    return {**cls.view(), "term_start": cls.term.start_date.isoformat(), "term_end": cls.term.end_date.isoformat(),
            "students": students,
            "assignments": [{**_view(a), "handed_in": n, "marked": k, "to_mark": t} for a, n, k, t in rows]}


async def submissions(db, assignment_id: int, viewer: Viewer) -> dict[str, Any]:
    """The assignment with everyone in the class: what they handed in and their marks."""
    a = await _find(db, assignment_id)
    cls = await open_class(db, class_of(a), viewer, Assignment)
    s, m = AssignmentSubmission, AssignmentMark
    files = select(func.count(SubmissionFile.id)).where(SubmissionFile.submission_id == s.id).correlate(s).scalar_subquery()
    rows = (await db.execute(
        select(Student.id, Student.student_id, User.full_name, s.submitted_at, files, m)
        .join(User, User.id == Student.user_id)
        .outerjoin(s, and_(s.student_id == Student.id, s.assignment_id == a.id))
        .outerjoin(m, and_(m.student_id == Student.id, m.assignment_id == a.id))
        .where(or_(_members(cls), s.id.isnot(None), m.id.isnot(None))).order_by(User.full_name, Student.id))).all()
    return {**cls.view(), "assignment": _view(a), "students": [{
        "student_id": student_id, "student_number": number, "name": name,
        "submitted_at": submitted_at and _iso(submitted_at), "late": bool(submitted_at and _is_late(a, submitted_at)),
        "files": count if submitted_at else 0, "mark": _mark_view(mark),
    } for student_id, number, name, submitted_at, count, mark in rows]}


async def _work(db, assignment_id: int, student_id: int) -> tuple[Optional[AssignmentSubmission], Optional[AssignmentMark]]:
    return tuple([(await db.execute(select(model).where(model.assignment_id == assignment_id, model.student_id == student_id)
                                    .execution_options(populate_existing=True))).scalars().first()
                  for model in (AssignmentSubmission, AssignmentMark)])


async def _files(db, submission_ids: Sequence[int]) -> dict[int, list[SubmissionFile]]:
    found: dict[int, list[SubmissionFile]] = {}
    if submission_ids:
        for f in (await db.execute(select(SubmissionFile).where(in_ids(SubmissionFile.submission_id, submission_ids))
                                   .order_by(SubmissionFile.id))).scalars():
            found.setdefault(f.submission_id, []).append(f)
    return found


def _submission_view(a: Assignment, submission: Optional[AssignmentSubmission], files: Sequence[SubmissionFile]) -> Optional[dict[str, Any]]:
    return submission and {
        "submitted_at": _iso(submission.submitted_at), "late": _is_late(a, submission.submitted_at), "text": submission.text,
        "files": [{"id": f.id, "file_name": f.file_name, "size_bytes": f.size_bytes} for f in files]}


async def student_work(db, assignment_id: int, student_id: int, viewer: Viewer) -> dict[str, Any]:
    """What one student handed in, for the teacher."""
    a = await _find(db, assignment_id)
    await open_class(db, class_of(a), viewer, Assignment)
    submission, mark = await _work(db, assignment_id, student_id)
    files = await _files(db, [submission.id]) if submission else {}
    return {"submission": _submission_view(a, submission, files.get(submission.id, []) if submission else []),
            "mark": _mark_view(mark)}


# ---------------------------------------------------------------------------- marking


async def _name_mark(db, mark: AssignmentMark, assignment: Assignment, student: Student) -> None:
    """For the change log."""
    name = (await db.execute(select(User.full_name).where(User.id == student.user_id))).scalar()
    mark.audit_name = f"{name} ({student.student_id}), {assignment.title}"


async def mark(db, assignment_id: int, student_id: int, viewer: Viewer, actor: User, *, marks: Optional[Decimal],
               feedback: Optional[str], seen: Optional[datetime]) -> None:
    """Give or correct the marks and feedback; the student sees them at once. ``seen`` is the
    ``submitted_at`` the teacher looked at. Work handed in on paper can be marked too."""
    a = await _find(db, assignment_id, lock=True)
    cls = await editable_class(db, class_of(a), viewer, Assignment)
    if cls.visible_from:
        raise error("term_not_started", f"{cls.term.semester_name} hasn't started yet")
    submission, existing = await _work(db, assignment_id, student_id)
    if (submission and submission.submitted_at) != seen:
        raise error("submission_changed", "The student handed in again after you opened this. Look at the new work first")
    member = existing or submission or (await db.execute(
        select(Student.id).join(User, User.id == Student.user_id).where(Student.id == student_id, _members(cls)))).first()
    if not member:
        raise error("student_not_in_class", "This student isn't in the class", 404)
    if a.max_marks is None:
        if marks is not None:
            raise error("invalid_marks", "This assignment has no marks, only feedback", 422)
    elif marks is None or not 0 <= marks <= a.max_marks or marks != round(marks, 2):
        raise error("invalid_marks", f"Marks must be from 0 to {_number(a.max_marks):g}, with at most 2 decimals", 422)
    student = await db.get(Student, student_id)
    row = existing or AssignmentMark(assignment_id=assignment_id, student_id=student_id)
    await _name_mark(db, row, a, student)
    row.marks, row.feedback, row.marked_by, row.marked_at = marks, _text(feedback), actor.id, app_now()
    if existing is None:
        db.add(row)
        subject = await db.get(Subject, a.subject_id)
        db.add(_notice(actor, f"Assignment marked in {subject.name}", f"{a.title}: your teacher's answer is on the Assignments page.",
                       scope=NotificationScope.individual, target_user_id=student.user_id))
    await db.flush()


async def unmark(db, assignment_id: int, student_id: int, viewer: Viewer) -> None:
    """Take the mark back, so that the student can hand in again."""
    a = await _find(db, assignment_id, lock=True)
    await editable_class(db, class_of(a), viewer, Assignment)
    _, existing = await _work(db, assignment_id, student_id)
    if existing is None:
        raise error("not_marked", "This work isn't marked", 404)
    await _name_mark(db, existing, a, await db.get(Student, student_id))
    await db.delete(existing)
    await db.flush()


# ---------------------------------------------------------------------------- students


def _closed(a: Assignment, marked: bool, term_end) -> Optional[tuple[str, str]]:
    """Why a student can't hand in (any more)."""
    if marked:
        return "already_marked", "Your teacher has marked this, so it can't be changed"
    if app_today() > term_end:
        return "term_closed", "The term is over"
    if not a.allow_late and app_now() >= _deadline(a):
        return "too_late", "The due time has passed, and late work isn't accepted"
    return None


async def assignments_of_student(db, student: Student, term_id: Optional[int]) -> dict[str, Any]:
    """The student's subjects of a term with their assignments, what they handed in and their marks."""
    async def load(where) -> list[tuple[Assignment, dict[str, Any]]]:
        s, m = AssignmentSubmission, AssignmentMark
        rows = (await db.execute(
            select(Assignment, SemesterConfiguration.end_date, s, m)
            .join(SemesterConfiguration, SemesterConfiguration.id == Assignment.term_id)
            .outerjoin(s, and_(s.assignment_id == Assignment.id, s.student_id == student.id))
            .outerjoin(m, and_(m.assignment_id == Assignment.id, m.student_id == student.id))
            .where(where).order_by(Assignment.due_at, Assignment.id))).all()
        files = await _files(db, [r[2].id for r in rows if r[2]])
        views = []
        for a, term_end, submission, mark_ in rows:
            closed = _closed(a, mark_ is not None, term_end)
            views.append((a, {**_view(a), "submission": _submission_view(a, submission, files.get(submission.id, []) if submission else []),
                              "mark": _mark_view(mark_), "can_hand_in": closed is None, "closed_reason": closed and closed[1]}))
        return views

    answer = await class_content.subjects_of_student(db, student, term_id, Assignment, load, label="assignments")
    return {**answer, "file_types": list(class_content.FILE_TYPES), "max_file_size": settings.max_file_size, "max_files": MAX_FILES}


async def check_can_hand_in(db, assignment_id: int, student: Student, *, lock: bool = False) -> Assignment:
    """The assignment, if the student may hand in now. Checked before files are stored, and again under the lock."""
    a = await _find(db, assignment_id, lock=lock)
    if not await in_class(db, student, class_of(a)):
        raise error("assignment_not_found", "This assignment no longer exists", 404)
    _, mark_ = await _work(db, assignment_id, student.id)
    term = await db.get(SemesterConfiguration, a.term_id)
    if closed := _closed(a, mark_ is not None, term.end_date):
        raise error(*closed)
    return a


def check_upload(text: Optional[str], sizes: Sequence[int]) -> None:
    if len(sizes) > MAX_FILES:
        raise error("too_many_files", f"Hand in at most {MAX_FILES} files. You can put more in one zip file", 422)
    if sum(sizes) > settings.max_file_size:
        raise error("file_too_large", f"The files together are larger than {settings.max_file_size // 1048576} MB", 413)
    if len(text or "") > MAX_TEXT:
        raise error("text_too_long", f"The text can have at most {MAX_TEXT:,} characters", 422)


async def hand_in(db, assignment_id: int, student: Student, *, text: Optional[str], keep: Sequence[int],
                  files: Sequence[dict[str, Any]]) -> list[str]:
    """Hand in, or replace what was handed in: the text, the earlier files in ``keep`` and new ``files``.
    Returns the stored files that are no longer used."""
    await check_can_hand_in(db, assignment_id, student, lock=True)
    submission, _ = await _work(db, assignment_id, student.id)
    earlier = (await _files(db, [submission.id])).get(submission.id, []) if submission else []
    kept = [f for f in earlier if f.id in set(keep)]
    text = _text(text)
    check_upload(text, [f.size_bytes for f in kept] + [f["size_bytes"] for f in files])
    if not (text or kept or files):
        raise error("nothing_to_hand_in", "Write something or add a file", 422)
    if submission is None:
        submission = AssignmentSubmission(assignment_id=assignment_id, student_id=student.id)
        db.add(submission)
    submission.text, submission.submitted_at = text, app_now()
    await db.flush()
    dropped = [f for f in earlier if f not in kept]
    for f in dropped:
        await db.delete(f)
    db.add_all([SubmissionFile(submission_id=submission.id, **f) for f in files])
    await db.flush()
    return [f.stored_name for f in dropped]


# ---------------------------------------------------------------------------- downloads


async def task_file(db, assignment_id: int, *, viewer: Optional[Viewer], student: Optional[Student]) -> tuple[Path, str]:
    a = await _find(db, assignment_id)
    if not await may_open(db, class_of(a), Assignment, viewer=viewer, student=student):
        raise error("assignment_not_found", "This assignment no longer exists", 404)
    if a.stored_name is None:
        raise error("no_file", "This assignment has no file", 404)
    return await class_content.stored_file(FOLDER, a.stored_name), a.file_name


async def submission_file(db, file_id: int, *, viewer: Optional[Viewer], student: Optional[Student]) -> tuple[Path, str]:
    """A file a student handed in: for that student, the class's teachers and admins."""
    found = (await db.execute(
        select(SubmissionFile, AssignmentSubmission.student_id, Assignment)
        .join(AssignmentSubmission, AssignmentSubmission.id == SubmissionFile.submission_id)
        .join(Assignment, Assignment.id == AssignmentSubmission.assignment_id).where(SubmissionFile.id == file_id))).first()
    if found is None or (student is not None and found[1] != student.id):
        raise error("file_not_found", "This file no longer exists", 404)
    file, _, assignment = found
    if student is None:
        await open_class(db, class_of(assignment), viewer, Assignment)
    return await class_content.stored_file(FOLDER, file.stored_name), file.file_name
