"""Adding many students from a CSV file (DOMAIN_RULES §3c).

``plan`` reads and checks the text; ``run`` does it again and creates everyone or nobody. Nothing is
kept between the two. Flushes; the caller commits.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.clock import app_today, utc_now
from app.models import Faculty, Student, User, UserRole
from app.services import csv_import
from app.services.account_setup import first_password_hash, new_links
from app.services.auth_sessions import SETUP_LINK_LIFETIME
from app.services.domain_errors import DomainError
from app.utils.student_id_generator import generate_faculty_code

REQUIRED = ("full_name", "email", "faculty", "semester")
#: Other names a column may have in the file
ALIASES = {
    "name": "full_name", "student_name": "full_name", "email_address": "email",
    "id": "student_id", "roll_no": "student_id", "roll_number": "student_id", "registration_no": "student_id",
    "faculty_name": "faculty", "faculty_code": "faculty", "program": "faculty", "phone": "phone_number", "mobile": "phone_number",
    "emergency_phone": "emergency_contact",
}
COLUMNS = (*REQUIRED, "student_id", "batch", "phone_number", "emergency_contact", "enrolled_on")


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
            **csv_import.report(self.rows, self.existing, self.problems, self.ignored_columns),
            "classes": [{"faculty": f, "semester": s, "students": n} for (f, s), n in sorted(classes.items())],
            "sample": [{"line": r.line, "full_name": r.full_name, "email": r.email, "student_id": r.student_id,
                        "faculty": r.faculty.name, "semester": r.semester, "batch": r.batch} for r in self.rows[:csv_import.SAMPLE_ROWS]],
        }


def _check_row(line: int, v: dict[str, str], faculties: dict[str, Faculty], this_year: int) -> tuple[Optional[Row], list[str]]:
    email, wrong = csv_import.check_person(v, required=REQUIRED, id_column="student_id")
    faculty = faculties.get(v.get("faculty", "").lower())
    if v.get("faculty") and faculty is None:
        wrong.append(f"There is no faculty named {v['faculty']}")
    semester = csv_import.whole_number(v.get("semester"))
    last = faculty.duration_semesters if faculty else 12
    if v.get("semester") and (semester is None or not 1 <= semester <= last):
        wrong.append(f"semester must be a number from 1 to {last}")
    batch = csv_import.whole_number(v["batch"]) if v.get("batch") else this_year
    if batch is None or not 1990 <= batch <= 2100:
        wrong.append("batch must be a year, such as 2026")
    wrong += csv_import.check_phones(v, "phone_number", "emergency_contact")
    enrolled_on = None
    if v.get("enrolled_on"):
        try:
            enrolled_on = date.fromisoformat(v["enrolled_on"])
        except ValueError:
            wrong.append("enrolled_on must be a date like 2026-09-13")
    if wrong:
        return None, wrong
    return Row(line, v["full_name"], email, faculty, semester, batch, v.get("student_id") or None, v.get("phone_number") or None,
               v.get("emergency_contact") or None, enrolled_on), []


async def plan(db, text: str) -> Plan:
    rows, ignored = csv_import.read(text, required=REQUIRED, columns=COLUMNS, aliases=ALIASES, people="students")
    out = Plan(ignored_columns=ignored)
    faculties = await csv_import.faculties_by_name(db)
    this_year, checked = app_today().year, []
    for line, values, too_many in rows:
        if too_many:
            out.problems.append((line, csv_import.TOO_MANY_CELLS))
            continue
        row, wrong = _check_row(line, values, faculties, this_year)
        out.problems += [(line, w + ".") for w in wrong]
        if row:
            checked.append(row)

    unique = csv_import.drop_repeated(checked, "student_id", "Student ID", out.problems)
    lower_id, lower_email = func.lower(Student.student_id), func.lower(User.email)
    accounts = select(lower_email, User.role, Student.student_id).outerjoin(Student, Student.user_id == User.id)
    by_email = {e: (role, sid) for e, role, sid in await csv_import.lookup(db, accounts, lower_email, [r.email for r in unique])}
    holders = select(lower_id, lower_email).join(User, User.id == Student.user_id)
    by_id = dict(await csv_import.lookup(db, holders, lower_id, [r.student_id.lower() for r in unique if r.student_id]))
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


def _prefix(faculty: Faculty) -> str:
    return f"{faculty.code or generate_faculty_code(faculty.name)}{app_today().year}"


async def next_student_id(db, faculty: Faculty) -> str:
    """The next free ID of the faculty in this year, such as CSCI2026001. Two requests can get the
    same one: the column is unique, so the second fails."""
    prefix = _prefix(faculty)
    return f"{prefix}{await csv_import.next_number(db, Student.student_id, prefix):03d}"


async def _number(db, rows: list[Row]) -> None:
    """Give the rows without a student ID the next ones of their faculty and year (CSCI2026001)."""
    taken = {r.student_id.lower() for r in rows if r.student_id}
    following: dict[str, int] = {}
    for r in rows:
        if r.student_id:
            continue
        prefix = _prefix(r.faculty)
        if prefix not in following:
            following[prefix] = await csv_import.next_number(db, Student.student_id, prefix)
        while f"{prefix}{following[prefix]:03d}".lower() in taken:
            following[prefix] += 1
        r.student_id = f"{prefix}{following[prefix]:03d}"
        following[prefix] += 1


async def create(db, rows: list[Row]) -> list[tuple[Student, str]]:
    """Create the rows' students, each with a link to choose a password. A row without a student ID
    gets the next one. ``IntegrityError`` when an email or ID was taken in the meantime."""
    await _number(db, rows)
    # Nobody knows this password; each student sets their own through the link. bcrypt is slow, so one hash for all.
    locked = await first_password_hash()
    students = []
    for r in rows:
        user = User(email=r.email, full_name=r.full_name, hashed_password=locked, role=UserRole.student, is_active=True)
        students.append(Student(user=user, student_id=r.student_id, name=r.full_name, faculty=r.faculty.name, faculty_id=r.faculty.id,
                                semester=r.semester, year=(r.semester + 1) // 2, batch=r.batch, phone_number=r.phone_number,
                                emergency_contact=r.emergency_contact, enrolled_on=r.enrolled_on))
    db.add_all(students)
    await db.flush()
    return list(zip(students, await new_links(db, [s.user_id for s in students])))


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
