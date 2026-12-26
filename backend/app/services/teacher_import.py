"""Adding many teachers from a CSV file (DOMAIN_RULES §3d).

``plan`` reads and checks the text; ``run`` does it again and creates everyone or nobody. Nothing is
kept between the two. Flushes; the caller commits.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.clock import app_today, utc_now
from app.models import Faculty, Teacher, User, UserRole
from app.services import csv_import
from app.services.account_setup import first_password_hash, new_links
from app.services.auth_sessions import SETUP_LINK_LIFETIME
from app.services.domain_errors import DomainError

REQUIRED = ("full_name", "email")
#: Other names a column may have in the file
ALIASES = {
    "name": "full_name", "teacher_name": "full_name", "email_address": "email",
    "id": "teacher_id", "employee_id": "teacher_id", "staff_id": "teacher_id",
    "faculty_name": "faculty", "faculty_code": "faculty", "phone": "phone_number", "mobile": "phone_number",
    "office": "office_location",
}
COLUMNS = (*REQUIRED, "teacher_id", "faculty", "department", "phone_number", "office_location")


@dataclass
class Row:
    line: int
    full_name: str
    email: str
    teacher_id: Optional[str]
    faculty: Optional[Faculty]
    department: Optional[str]
    phone_number: Optional[str]
    office_location: Optional[str]


@dataclass
class Plan:
    rows: list[Row] = field(default_factory=list)  # teachers to create
    existing: int = 0  # already in Cohort: left as they are
    problems: list[tuple[int, str]] = field(default_factory=list)
    ignored_columns: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        faculties = Counter(r.faculty.name if r.faculty else None for r in self.rows)
        return {
            **csv_import.report(self.rows, self.existing, self.problems, self.ignored_columns),
            "faculties": [{"faculty": f, "teachers": n} for f, n in sorted(faculties.items(), key=lambda x: (x[0] is None, x[0]))],
            "sample": [{"line": r.line, "full_name": r.full_name, "email": r.email, "teacher_id": r.teacher_id,
                        "faculty": r.faculty.name if r.faculty else None, "department": r.department}
                       for r in self.rows[:csv_import.SAMPLE_ROWS]],
        }


def _check_row(line: int, v: dict[str, str], faculties: dict[str, Faculty]) -> tuple[Optional[Row], list[str]]:
    email, wrong = csv_import.check_person(v, required=REQUIRED, id_column="teacher_id")
    faculty = faculties.get(v.get("faculty", "").lower())
    if v.get("faculty") and faculty is None:
        wrong.append(f"There is no faculty named {v['faculty']}")
    wrong += [f"{column} is too long" for column in ("department", "office_location") if len(v.get(column, "")) > 255]
    wrong += csv_import.check_phones(v, "phone_number")
    if wrong:
        return None, wrong
    return Row(line, v["full_name"], email, v.get("teacher_id") or None, faculty, v.get("department") or None,
               v.get("phone_number") or None, v.get("office_location") or None), []


async def plan(db, text: str) -> Plan:
    rows, ignored = csv_import.read(text, required=REQUIRED, columns=COLUMNS, aliases=ALIASES, people="teachers")
    out, checked = Plan(ignored_columns=ignored), []
    faculties = await csv_import.faculties_by_name(db)
    for line, values, too_many in rows:
        if too_many:
            out.problems.append((line, csv_import.TOO_MANY_CELLS))
            continue
        row, wrong = _check_row(line, values, faculties)
        out.problems += [(line, w + ".") for w in wrong]
        if row:
            checked.append(row)
    unique = csv_import.drop_repeated(checked, "teacher_id", "Teacher ID", out.problems)

    lower_id, lower_email = func.lower(Teacher.teacher_id), func.lower(User.email)
    accounts = select(lower_email, Teacher.teacher_id).select_from(User).outerjoin(Teacher, Teacher.user_id == User.id)
    by_email = dict(await csv_import.lookup(db, accounts, lower_email, [r.email for r in unique]))
    holders = select(lower_id, lower_email).select_from(Teacher).join(User, User.id == Teacher.user_id)
    by_id = dict(await csv_import.lookup(db, holders, lower_id, [r.teacher_id.lower() for r in unique if r.teacher_id]))
    for r in unique:
        known, own_id = r.email in by_email, by_email.get(r.email)
        holder = by_id.get(r.teacher_id.lower()) if r.teacher_id else None
        if not known and holder is None:
            out.rows.append(r)
        elif own_id and (r.teacher_id is None or holder == r.email):
            out.existing += 1
        elif not known:
            out.problems.append((r.line, f"Teacher ID {r.teacher_id} already belongs to {holder}."))
        elif own_id:
            out.problems.append((r.line, f"{r.email} already has the teacher ID {own_id}."))
        else:
            out.problems.append((r.line, f"{r.email} already has an account that isn't a teacher's."))
    return out


def _prefix() -> str:
    return f"TCHR{app_today().year}"


async def next_teacher_id(db) -> str:
    """The next free ID of this year, such as TCHR2026001. Two requests can get the same one: the
    column is unique, so the second has to ask again."""
    return f"{_prefix()}{await csv_import.next_number(db, Teacher.teacher_id, _prefix()):03d}"


async def _create(db, rows: list[Row]) -> list[tuple[Teacher, str]]:
    number, taken = await csv_import.next_number(db, Teacher.teacher_id, _prefix()), {r.teacher_id.lower() for r in rows if r.teacher_id}
    for r in rows:
        while r.teacher_id is None:
            candidate, number = f"{_prefix()}{number:03d}", number + 1
            if candidate.lower() not in taken:
                r.teacher_id = candidate
    locked = await first_password_hash()  # nobody knows it; bcrypt is slow, so one hash for all
    teachers = [Teacher(user=User(email=r.email, full_name=r.full_name, hashed_password=locked, role=UserRole.faculty, is_active=True),
                        teacher_id=r.teacher_id, name=r.full_name, faculty_id=r.faculty.id if r.faculty else None,
                        department=r.department, phone_number=r.phone_number, office_location=r.office_location) for r in rows]
    db.add_all(teachers)
    await db.flush()
    return list(zip(teachers, await new_links(db, [t.user_id for t in teachers])))


async def run(db, text: str, *, expected: int) -> dict[str, Any]:
    """Create the teachers. ``expected`` is the number the admin saw when checking the file."""
    changed = DomainError("teachers_changed", "Teachers were added since the file was checked. Check it again.", http_status=409)
    p = await plan(db, text)
    if p.problems:
        raise DomainError("file_has_problems", "The file has problems. Nothing was imported.", http_status=422, details=p.to_dict())
    if len(p.rows) != expected:
        raise changed
    if not p.rows:
        raise DomainError("nothing_to_import", "Every teacher in the file already has an account.", http_status=409)
    try:
        created = await _create(db, p.rows)
    except IntegrityError:
        raise changed from None
    accounts = [{"teacher_id": r.teacher_id, "full_name": r.full_name, "email": r.email, "faculty": r.faculty.name if r.faculty else None,
                 "setup_url": url} for r, (_, url) in zip(p.rows, created)]
    return {"created": len(accounts), "existing": p.existing, "links_expire_at": utc_now() + SETUP_LINK_LIFETIME, "accounts": accounts}
