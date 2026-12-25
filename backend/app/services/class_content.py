"""What course materials and assignments share: files in ``UPLOAD_DIR``, and who may see and change
what belongs to a class (term, faculty, semester, subject). Rules: DOMAIN_RULES §11.

The class's teachers change its things until the term's timetable is out of use; an admin with
``manage_academics`` always can. Students see those of the classes they were in, and of subjects
they retake, once the term has started.
"""
from __future__ import annotations

import asyncio
import re
import shutil
import uuid
from pathlib import Path
from typing import Any, BinaryIO, Callable, NamedTuple, Optional

from sqlalchemy import func, or_, select, tuple_
from sqlalchemy.orm import aliased

from app.core.clock import app_today
from app.core.config import settings
from app.models import ClassSchedule, Faculty, SemesterConfiguration, Student, Subject, SubjectRetake, Teacher
from app.services.cohort_history import load_stays
from app.services.domain_errors import DomainError
from app.services.results import ClassKey, Viewer
from app.services.term_service import get_reporting_term, load_terms, teaching_term_ids

#: Types a course needs. Programs and web pages are left out: they could harm whoever opens them.
FILE_TYPES = ("pdf", "doc", "docx", "ppt", "pptx", "xls", "xlsx", "odt", "odp", "ods", "txt", "md", "csv",
              "png", "jpg", "jpeg", "gif", "webp", "mp3", "m4a", "mp4", "zip")


class OpenClass(NamedTuple):
    key: ClassKey
    term: SemesterConfiguration
    faculty: Faculty
    subject: Subject
    can_edit: bool

    @property
    def visible_from(self) -> Optional[str]:
        """The day students start to see it, while the term hasn't started."""
        return self.term.start_date.isoformat() if self.term.start_date > app_today() else None

    def view(self) -> dict[str, Any]:
        return {**self.key._asdict(), "term_name": self.term.semester_name, "faculty_name": self.faculty.name,
                "subject_name": self.subject.name, "subject_code": self.subject.code, "can_edit": self.can_edit,
                "visible_from": self.visible_from, "file_types": list(FILE_TYPES), "max_file_size": settings.max_file_size}


def error(code: str, message: str, http_status: int = 409, **details: Any) -> DomainError:
    return DomainError(code, message, http_status=http_status, details=details)


# ---------------------------------------------------------------------------- files


def _path(folder: str, stored_name: str) -> Path:
    return Path(settings.upload_dir) / folder / stored_name[:2] / stored_name


def _clean_name(name: Optional[str]) -> str:
    """The file's own name without folders or characters that have no place in a name."""
    base = re.split(r"[\\/]", name or "")[-1]
    base = re.sub(r'[\x00-\x1f\x7f<>:"|?*\u202a-\u202e\u2066-\u2069]', "", base).strip(" .")
    stem, dot, extension = base.rpartition(".")
    if not dot or not stem or extension.lower() not in FILE_TYPES:
        raise error("file_type_not_allowed", f"This type of file can't be shared. Allowed: {', '.join(FILE_TYPES)}", 422)
    return f"{stem[:200]}.{extension.lower()}"


async def store_file(folder: str, name: Optional[str], content: BinaryIO, size: int) -> dict[str, Any]:
    """Check and save an uploaded file; the columns that describe it."""
    file_name = _clean_name(name)
    if size <= 0:
        raise error("empty_file", "This file is empty", 422)
    if size > settings.max_file_size:
        raise error("file_too_large", f"The file is larger than {settings.max_file_size // 1048576} MB", 413)
    stored_name = uuid.uuid4().hex

    def write() -> None:
        path = _path(folder, stored_name)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("xb") as target:
                shutil.copyfileobj(content, target)
        except BaseException:
            path.unlink(missing_ok=True)
            raise

    await asyncio.to_thread(write)
    return {"file_name": file_name, "stored_name": stored_name, "size_bytes": size}


async def delete_file(folder: str, stored_name: Optional[str]) -> None:
    if stored_name:
        await asyncio.to_thread(_path(folder, stored_name).unlink, missing_ok=True)


def clean_title(value: Optional[str]) -> str:
    title = " ".join((value or "").split())
    if not title or len(title) > 200:
        raise error("invalid_title", "Give it a title of at most 200 characters", 422)
    return title


# ---------------------------------------------------------------------------- staff


async def open_class(db, key: ClassKey, viewer: Viewer, model: Any) -> OpenClass:
    """The class, if the viewer may see it. A class that left the timetable is found while it has ``model`` rows."""
    teachers = set((await db.execute(
        select(ClassSchedule.teacher_id).where(*key.matches(ClassSchedule), ClassSchedule.is_active.isnot(False)).distinct()
    )).scalars())
    if not viewer.is_admin and (viewer.teacher_id is None or viewer.teacher_id not in teachers):
        raise error("not_your_class", "You don't teach this class in that term", 403)
    if not teachers and (await db.execute(select(model.id).where(*key.matches(model)).limit(1))).first() is None:
        raise error("class_not_found", "This class isn't in that term's timetable", 404)
    term, faculty, subject = [await db.get(row, i) for row, i in (
        (SemesterConfiguration, key.term_id), (Faculty, key.faculty_id), (Subject, key.subject_id))]
    can_edit = viewer.manages if viewer.is_admin else (
        term.end_date >= app_today() or term.id in await teaching_term_ids(db))
    return OpenClass(key, term, faculty, subject, can_edit)


async def editable_class(db, key: ClassKey, viewer: Viewer, model: Any) -> OpenClass:
    cls = await open_class(db, key, viewer, model)
    if not cls.can_edit:
        raise error("term_closed", f"{cls.term.semester_name} is over, so this can't be changed any more")
    return cls


def class_of(row: Any) -> ClassKey:
    return ClassKey(*(getattr(row, field) for field in ClassKey._fields))


async def list_classes(db, viewer: Viewer, model: Any, *, label: str, term_id: Optional[int], faculty_id: Optional[int],
                       semester: Optional[int], skip: int, limit: int) -> dict[str, Any]:
    """Classes of a term (default: current, else the last one) with how many ``model`` rows they have, as ``label``."""
    terms = await load_terms(db)
    if term_id is None:
        term = await get_reporting_term(db) or next(iter(terms), None)
        term_id = term.id if term else None
    c, m = ClassSchedule, model
    same_class = lambda other: [getattr(other, f) == getattr(c, f) for f in ClassKey._fields]  # noqa: E731
    count = select(func.count(m.id)).where(*same_class(m)).correlate(c).scalar_subquery()
    where = [c.term_id == term_id, or_(c.is_active.isnot(False), select(m.id).where(*same_class(m)).correlate(c).exists())]
    if faculty_id is not None:
        where.append(c.faculty_id == faculty_id)
    if semester is not None:
        where.append(c.semester == semester)
    if not viewer.is_admin:
        mine = aliased(ClassSchedule)
        where.append(select(mine.id).where(*same_class(mine), mine.teacher_id == viewer.teacher_id,
                                           mine.is_active.isnot(False)).correlate(c).exists())
    base = (
        select(c.term_id, c.faculty_id, c.semester, c.subject_id, Faculty.name.label("faculty_name"),
               Subject.name.label("subject_name"), Subject.code.label("subject_code"), count.label(label),
               func.array_remove(func.array_agg(Teacher.name.distinct()), None).label("teachers"))
        .join(Faculty, Faculty.id == c.faculty_id).join(Subject, Subject.id == c.subject_id)
        .outerjoin(Teacher, Teacher.id == c.teacher_id)
        .where(*where).group_by(c.term_id, c.faculty_id, c.semester, c.subject_id, Faculty.id, Subject.id)
    )
    total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    rows = (await db.execute(base.order_by(Faculty.name, c.semester, Subject.name, c.subject_id, c.faculty_id)
                             .offset(skip).limit(limit))).mappings().all()
    return {"term_id": term_id, "terms": [{"id": t.id, "name": t.name} for t in reversed(terms)], "total": total,
            "classes": [dict(r) for r in rows]}


# ---------------------------------------------------------------------------- students


async def student_classes(db, student: Student) -> tuple[list, set[tuple[int, int, int]], set[ClassKey]]:
    """Terms that have started, the (term, faculty, semester) the student was in, and the classes they retake."""
    today = app_today()
    terms = [t for t in await load_terms(db) if t.start_date <= today]
    if not terms:
        return [], set(), set()
    stays = (await load_stays(db, [student], Student.id == student.id, start=terms[0].start_date, end=today))[student.id]
    groups = {
        (t.id, s.faculty_id, s.semester) for t in terms for s in stays
        if (s.start is None or s.start <= min(t.end_date, today)) and (s.end is None or s.end >= t.start_date)}
    started = {t.id for t in terms}
    k = SubjectRetake
    retakes = {ClassKey(*row) for row in (await db.execute(
        select(k.term_id, k.faculty_id, k.semester, k.subject_id).where(k.student_id == student.id))).all()}
    return terms, groups, {r for r in retakes if r.term_id in started}


async def subjects_of_student(db, student: Student, term_id: Optional[int], model: Any, load: Callable, *, label: str) -> dict[str, Any]:
    """The student's subjects of a term (default: the newest one they were in a class). ``load(where)``
    returns ``(row, view)`` pairs of ``model``; each subject lists its views as ``label``."""
    terms, groups, retakes = await student_classes(db, student)
    mine = {g[0] for g in groups} | {r.term_id for r in retakes}
    own_terms = [t for t in reversed(terms) if t.id in mine]
    if term_id is None and own_terms:
        term_id = own_terms[0].id
    answer = {"term_id": term_id, "terms": [{"id": t.id, "name": t.name} for t in own_terms], "subjects": []}
    if term_id not in mine:
        return {**answer, "term_id": None}

    here = [g for g in groups if g[0] == term_id]  # a handful at most: one class, or two after a move
    again = [r for r in retakes if r.term_id == term_id]

    def visible(table) -> Any:
        return or_(tuple_(table.term_id, table.faculty_id, table.semester).in_(here),
                   tuple_(table.term_id, table.faculty_id, table.semester, table.subject_id).in_([tuple(r) for r in again]))

    found: dict[ClassKey, list] = {}
    for row, view in await load(visible(model)):
        found.setdefault(class_of(row), []).append(view)
    c = ClassSchedule
    timetabled = {ClassKey(*row) for row in (await db.execute(
        select(c.term_id, c.faculty_id, c.semester, c.subject_id).where(visible(c), c.is_active.isnot(False)).distinct())).all()}
    keys = timetabled | set(found)
    names = {s.id: s for s in (await db.execute(
        select(Subject).where(Subject.id.in_({k.subject_id for k in keys})))).scalars()} if keys else {}
    answer["subjects"] = sorted(({
        **key._asdict(), "subject_name": names[key.subject_id].name, "subject_code": names[key.subject_id].code,
        "retake": key[:3] not in groups, label: found.get(key, []),
    } for key in keys), key=lambda s: (s["subject_name"], s["subject_id"], s["faculty_id"], s["semester"]))
    return answer


async def in_class(db, student: Student, key: ClassKey) -> bool:
    """Whether the student was in this class (or retakes the subject with it) and its term has started."""
    _, groups, retakes = await student_classes(db, student)
    return key[:3] in groups or key in retakes


async def may_open(db, key: ClassKey, model: Any, *, viewer: Optional[Viewer], student: Optional[Student]) -> bool:
    """Whether a student may see the class's things; staff who may not get the error of ``open_class``."""
    if student is not None:
        return await in_class(db, student, key)
    await open_class(db, key, viewer, model)
    return True


async def stored_file(folder: str, stored_name: str) -> Path:
    path = _path(folder, stored_name)
    if not await asyncio.to_thread(path.is_file):
        raise error("file_missing", "This file is missing on the server. Ask for it to be uploaded again", 404)
    return path
