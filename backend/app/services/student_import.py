"""Adding many students from a CSV file (DOMAIN_RULES §3c).

``plan`` reads and checks the text; ``run`` does it again and creates everyone or nobody. Nothing is
kept between the two. Flushes; the caller commits.
"""
from __future__ import annotations

import csv
import io
import re
import secrets
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Iterable, Optional

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.clock import app_today, utc_now
from app.core.security import aget_password_hash
from app.models import Faculty, Student, User, UserRole
from app.services import email_outbox
from app.services.auth_sessions import SETUP_LINK_LIFETIME, new_reset_token, reset_url
from app.services.domain_errors import DomainError
from app.utils.student_id_generator import generate_faculty_code

MAX_ROWS = 5000
PROBLEMS_SHOWN = 200
SAMPLE_ROWS = 10
LOOKUP_CHUNK = 1000

REQUIRED = ("full_name", "email", "faculty", "semester")
#: Other names a column may have in the file
ALIASES = {
    "name": "full_name", "student_name": "full_name", "email_address": "email",
    "id": "student_id", "roll_no": "student_id", "roll_number": "student_id", "registration_no": "student_id",
    "faculty_name": "faculty", "faculty_code": "faculty", "program": "faculty", "phone": "phone_number", "mobile": "phone_number",
    "emergency_phone": "emergency_contact",
}
COLUMNS = (*REQUIRED, "student_id", "batch", "phone_number", "emergency_contact", "enrolled_on")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._/-]{0,49}")
_PHONE = re.compile(r"[0-9+() -]{5,20}")


@dataclass
class Row:
    line: int
    full_name: str
    email: str
    faculty: Faculty
    semester: int
    batch: int
    student_id: Optional[str]
    phone_number: Optional[str]
    emergency_contact: Optional[str]
    enrolled_on: Optional[date]


@dataclass
class Plan:
    rows: list[Row] = field(default_factory=list)  # students to create
    existing: int = 0  # already in Cohort: left as they are
    problems: list[tuple[int, str]] = field(default_factory=list)
    ignored_columns: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        classes = Counter((r.faculty.name, r.semester) for r in self.rows)
        return {
            "ready": len(self.rows), "existing": self.existing, "problem_count": len(self.problems),
            "problems": [{"line": line, "message": message} for line, message in sorted(self.problems, key=lambda p: p[0])[:PROBLEMS_SHOWN]],
            "ignored_columns": self.ignored_columns,
            "classes": [{"faculty": f, "semester": s, "students": n} for (f, s), n in sorted(classes.items())],
            "sample": [{"line": r.line, "full_name": r.full_name, "email": r.email, "student_id": r.student_id,
                        "faculty": r.faculty.name, "semester": r.semester, "batch": r.batch} for r in self.rows[:SAMPLE_ROWS]],
        }


def _file_error(message: str) -> DomainError:
    return DomainError("unreadable_file", message, http_status=422)


def _read(text: str) -> tuple[list[tuple[int, dict[str, str], bool]], list[str]]:
    """``(line, values, too_many_cells)`` for each filled row, and the columns that aren't used."""
    text = text.lstrip("\ufeff")
    if "\x00" in text or "\ufffd" in text:
        raise _file_error('The file has unreadable characters. In Excel, save it as "CSV UTF-8 (Comma delimited)".')
    first = next((line for line in text.splitlines() if line.strip()), "")
    delimiter = max(",;\t", key=first.count)  # Excel uses ; in some regions
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    header: Optional[list[str]] = None
    rows, titles = [], []
    try:
        for cells in reader:
            cells = [" ".join(c.split()) for c in cells]
            if not any(cells):
                continue
            if header is None:
                titles = cells
                header = [re.sub(r"[ \-.]+", "_", c.lower()).strip("_") for c in cells]
                header = [ALIASES.get(h, h) for h in header]
                continue
            if len(rows) == MAX_ROWS:
                raise _file_error(f"One file can have at most {MAX_ROWS} students. Split it into several.")
            rows.append((reader.line_num, dict(zip(header, cells)), any(cells[len(header):])))
    except csv.Error as exc:
        raise _file_error(f"Line {reader.line_num} can't be read: {exc}.") from None
    if header is None:
        raise _file_error("The file is empty.")
    if missing := [c for c in REQUIRED if c not in header]:
        raise _file_error(f"The first line must name the columns. Missing: {', '.join(missing)}.")
    if twice := [c for c in COLUMNS if header.count(c) > 1]:
        raise _file_error(f"The file has more than one column for {', '.join(twice)}.")
    if not rows:
        raise _file_error("The file has no students.")
    return rows, [t for t, h in zip(titles, header) if t and h not in COLUMNS]


def _check_row(line: int, v: dict[str, str], faculties: dict[str, Faculty], this_year: int) -> tuple[Optional[Row], list[str]]:
    wrong: list[str] = []
    for column in REQUIRED:
        if not v.get(column):
            wrong.append(f"{column} is empty")
    name = v.get("full_name", "")
    if len(name) > 255:
        wrong.append("full_name is too long")
    email = v.get("email", "")
    if email:
        try:
            email = validate_email(email, check_deliverability=False).normalized.lower()
        except EmailNotValidError:
            wrong.append(f"{email} is not a valid email address")
    faculty = faculties.get(v.get("faculty", "").lower())
    if v.get("faculty") and faculty is None:
        wrong.append(f"There is no faculty named {v['faculty']}")
    semester = _whole_number(v.get("semester"))
    last = faculty.duration_semesters if faculty else 12
    if v.get("semester") and (semester is None or not 1 <= semester <= last):
        wrong.append(f"semester must be a number from 1 to {last}")
    batch = _whole_number(v["batch"]) if v.get("batch") else this_year
    if batch is None or not 1990 <= batch <= 2100:
        wrong.append("batch must be a year, such as 2026")
    student_id = v.get("student_id") or None
    if student_id and not _ID.fullmatch(student_id):
        wrong.append("student_id can have letters, digits, spaces and . _ / - (at most 50)")
    for column in ("phone_number", "emergency_contact"):
        if v.get(column) and not _PHONE.fullmatch(v[column]):
            wrong.append(f"{column} is not a phone number: {v[column][:30]}")
    enrolled_on = None
    if v.get("enrolled_on"):
        try:
            enrolled_on = date.fromisoformat(v["enrolled_on"])
        except ValueError:
            wrong.append("enrolled_on must be a date like 2026-09-13")
    if wrong:
        return None, wrong
    return Row(line, name, email, faculty, semester, batch, student_id, v.get("phone_number") or None,
               v.get("emergency_contact") or None, enrolled_on), []


def _whole_number(value: Optional[str]) -> Optional[int]:
    return int(value) if value and re.fullmatch(r"[0-9]{1,4}", value) else None


async def _lookup(db, column, values: Iterable[str], *columns) -> list[Any]:
    """Rows whose text ``column`` is one of ``values``, a chunk at a time."""
    found, values = [], sorted(set(values))
    for i in range(0, len(values), LOOKUP_CHUNK):
        found += (await db.execute(select(*columns).select_from(User).outerjoin(Student, Student.user_id == User.id)
                                   .where(column.in_(values[i:i + LOOKUP_CHUNK])))).all()
    return found


async def plan(db, text: str) -> Plan:
    rows, ignored = _read(text)
    out = Plan(ignored_columns=ignored)
    faculties: dict[str, Faculty] = {}
    for f in (await db.execute(select(Faculty))).scalars():
        for key in (f.code, f.name):  # a name wins over another faculty's code
            if key:
                faculties[" ".join(key.split()).lower()] = f
    this_year, checked = app_today().year, []
    for line, values, too_many in rows:
        if too_many:
            out.problems.append((line, "This row has more cells than there are columns. Put values with a comma in quotes."))
            continue
        row, wrong = _check_row(line, values, faculties, this_year)
        out.problems += [(line, w + ".") for w in wrong]
        if row:
            checked.append(row)

    seen: dict[tuple[str, str], int] = {}
    unique = []
    for r in checked:
        twice = [(label, value, seen[kind, value.lower()]) for kind, label, value in
                 (("email", "Email", r.email), ("id", "Student ID", r.student_id)) if value and (kind, value.lower()) in seen]
        if twice:
            out.problems += [(r.line, f"{label} {value} is also on line {line}.") for label, value, line in twice]
            continue
        seen["email", r.email] = r.line
        if r.student_id:
            seen["id", r.student_id.lower()] = r.line
        unique.append(r)

    lower_id = func.lower(Student.student_id)
    by_email = {e: (role, sid) for e, role, sid in await _lookup(
        db, func.lower(User.email), [r.email for r in unique], func.lower(User.email), User.role, Student.student_id)}
    by_id = dict(await _lookup(db, lower_id, [r.student_id.lower() for r in unique if r.student_id], lower_id, func.lower(User.email)))
    for r in unique:
        account = by_email.get(r.email)
        holder = by_id.get(r.student_id.lower()) if r.student_id else None
        if account is None and holder is None:
            out.rows.append(r)
        elif account and account[1] and (r.student_id is None or holder == r.email):
            out.existing += 1
        elif account is None:
            out.problems.append((r.line, f"Student ID {r.student_id} already belongs to {holder}."))
        elif account[1]:
            out.problems.append((r.line, f"{r.email} already has the student ID {account[1]}."))
        else:
            out.problems.append((r.line, f"{r.email} already has an account that isn't a student's."))
    return out


async def _number(db, rows: list[Row]) -> None:
    """Give the rows without a student ID the next ones of their faculty and year (CSCI2026001)."""
    year = app_today().year
    taken = {r.student_id.lower() for r in rows if r.student_id}
    following: dict[str, int] = {}
    for r in rows:
        if r.student_id:
            continue
        prefix = f"{r.faculty.code or generate_faculty_code(r.faculty.name)}{year}"
        if prefix not in following:
            used = (await db.execute(select(Student.student_id).where(
                func.lower(Student.student_id).startswith(prefix.lower(), autoescape=True)))).scalars()
            following[prefix] = max([int(i[len(prefix):]) for i in used if re.fullmatch("[0-9]{1,9}", i[len(prefix):])], default=0) + 1
        while f"{prefix}{following[prefix]:03d}".lower() in taken:
            following[prefix] += 1
        r.student_id = f"{prefix}{following[prefix]:03d}"
        following[prefix] += 1


async def create(db, rows: list[Row]) -> list[tuple[Student, str]]:
    """Create the rows' students, each with a link to choose a password. A row without a student ID
    gets the next one. ``IntegrityError`` when an email or ID was taken in the meantime."""
    await _number(db, rows)
    # Nobody knows this password; each student sets their own through the link. bcrypt is slow, so one hash for all.
    locked = await aget_password_hash(secrets.token_urlsafe(32))
    students = []
    for r in rows:
        user = User(email=r.email, full_name=r.full_name, hashed_password=locked, role=UserRole.student, is_active=True)
        students.append(Student(user=user, student_id=r.student_id, name=r.full_name, faculty=r.faculty.name, faculty_id=r.faculty.id,
                                semester=r.semester, year=(r.semester + 1) // 2, batch=r.batch, phone_number=r.phone_number,
                                emergency_contact=r.emergency_contact, enrolled_on=r.enrolled_on))
    db.add_all(students)
    await db.flush()
    out = []
    for s in students:
        token, raw = new_reset_token(s.user_id, "setup")
        db.add(token)
        out.append((s, reset_url(raw)))
    await db.flush()
    await email_outbox.enqueue_setup_links(db, [s.user_id for s in students])
    return out


async def run(db, text: str, *, expected: int) -> dict[str, Any]:
    """Create the students. ``expected`` is the number the admin saw when checking the file."""
    p = await plan(db, text)
    if p.problems:
        raise DomainError("file_has_problems", "The file has problems. Nothing was imported.", http_status=422, details=p.to_dict())
    if len(p.rows) != expected:
        raise DomainError("students_changed", "Students were added since the file was checked. Check it again.", http_status=409)
    if not p.rows:
        raise DomainError("nothing_to_import", "Every student in the file already has an account.", http_status=409)
    try:
        created = await create(db, p.rows)
    except IntegrityError:
        raise DomainError("students_changed", "Students were added since the file was checked. Check it again.", http_status=409) from None
    accounts = [{"student_id": r.student_id, "full_name": r.full_name, "email": r.email, "faculty": r.faculty.name,
                 "semester": r.semester, "setup_url": url} for r, (_, url) in zip(p.rows, created)]
    return {"created": len(accounts), "existing": p.existing, "links_expire_at": utc_now() + SETUP_LINK_LIFETIME, "accounts": accounts}
