"""What adding students and teachers from a CSV file has in common (DOMAIN_RULES §3c, §3d)."""
from __future__ import annotations

import csv
import io
import re
from typing import Any, Iterable, Optional, Sequence

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import func, select

from app.models import Faculty
from app.services.domain_errors import DomainError

MAX_ROWS = 5000
PROBLEMS_SHOWN = 200
SAMPLE_ROWS = 10
LOOKUP_CHUNK = 1000
TOO_MANY_CELLS = "This row has more cells than there are columns. Put values with a comma in quotes."

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._/-]{0,49}")
_PHONE = re.compile(r"[0-9+() -]{5,20}")


def file_error(message: str) -> DomainError:
    return DomainError("unreadable_file", message, http_status=422)


def read(text: str, *, required: Sequence[str], columns: Sequence[str], aliases: dict[str, str],
         people: str) -> tuple[list[tuple[int, dict[str, str], bool]], list[str]]:
    """``(line, values, too_many_cells)`` for each filled row, and the columns that aren't used."""
    text = text.lstrip("\ufeff")
    if "\x00" in text or "\ufffd" in text:
        raise file_error('The file has unreadable characters. In Excel, save it as "CSV UTF-8 (Comma delimited)".')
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
                header = [aliases.get(h, h) for h in header]
                continue
            if len(rows) == MAX_ROWS:
                raise file_error(f"One file can have at most {MAX_ROWS} {people}. Split it into several.")
            rows.append((reader.line_num, dict(zip(header, cells)), any(cells[len(header):])))
    except csv.Error as exc:
        raise file_error(f"Line {reader.line_num} can't be read: {exc}.") from None
    if header is None:
        raise file_error("The file is empty.")
    if missing := [c for c in required if c not in header]:
        raise file_error(f"The first line must name the columns. Missing: {', '.join(missing)}.")
    if twice := [c for c in columns if header.count(c) > 1]:
        raise file_error(f"The file has more than one column for {', '.join(twice)}.")
    if not rows:
        raise file_error(f"The file has no {people}.")
    return rows, [t for t, h in zip(titles, header) if t and h not in columns]


def check_person(v: dict[str, str], *, required: Sequence[str], id_column: str) -> tuple[str, list[str]]:
    """The email in its stored form, and what is wrong with the cells every kind of person has."""
    wrong = [f"{column} is empty" for column in required if not v.get(column)]
    if len(v.get("full_name", "")) > 255:
        wrong.append("full_name is too long")
    email = v.get("email", "")
    if email:
        try:
            email = validate_email(email, check_deliverability=False).normalized.lower()
        except EmailNotValidError:
            wrong.append(f"{email} is not a valid email address")
    if v.get(id_column) and not _ID.fullmatch(v[id_column]):
        wrong.append(f"{id_column} can have letters, digits, spaces and . _ / - (at most 50)")
    return email, wrong


def check_phones(v: dict[str, str], *columns: str) -> list[str]:
    return [f"{c} is not a phone number: {v[c][:30]}" for c in columns if v.get(c) and not _PHONE.fullmatch(v[c])]


async def faculties_by_name(db) -> dict[str, Faculty]:
    """By lower-case code and name; a name wins over another faculty's code."""
    out: dict[str, Faculty] = {}
    rows = (await db.execute(select(Faculty))).scalars().all()
    for key_of in (lambda f: f.code, lambda f: f.name):
        for f in rows:
            if key_of(f):
                out[" ".join(key_of(f).split()).lower()] = f
    return out


def drop_repeated(rows: list, id_attr: str, id_label: str, problems: list[tuple[int, str]]) -> list:
    """The rows without those whose email or ID is on an earlier line; those are added to ``problems``."""
    seen: dict[tuple[str, str], int] = {}
    unique = []
    for r in rows:
        number = getattr(r, id_attr)
        twice = [(label, value, seen[kind, value.lower()]) for kind, label, value in
                 (("email", "Email", r.email), ("id", id_label, number)) if value and (kind, value.lower()) in seen]
        if twice:
            problems += [(r.line, f"{label} {value} is also on line {line}.") for label, value, line in twice]
            continue
        seen["email", r.email] = r.line
        if number:
            seen["id", number.lower()] = r.line
        unique.append(r)
    return unique


async def lookup(db, query, column, values: Iterable[str]) -> list[Any]:
    """The rows of ``query`` whose text ``column`` is one of ``values``, a chunk at a time."""
    found, values = [], sorted(set(values))
    for i in range(0, len(values), LOOKUP_CHUNK):
        found += (await db.execute(query.where(column.in_(values[i:i + LOOKUP_CHUNK])))).all()
    return found


async def next_number(db, column, prefix: str) -> int:
    """One more than the highest number that follows ``prefix`` in ``column`` (also above 999)."""
    used = (await db.execute(select(column).where(func.lower(column).startswith(prefix.lower(), autoescape=True)))).scalars()
    return max([int(i[len(prefix):]) for i in used if re.fullmatch("[0-9]{1,9}", i[len(prefix):])], default=0) + 1


def report(rows: list, existing: int, problems: list[tuple[int, str]], ignored_columns: list[str]) -> dict[str, Any]:
    """The part of a check's answer that doesn't depend on who is imported."""
    return {
        "ready": len(rows), "existing": existing, "problem_count": len(problems),
        "problems": [{"line": line, "message": message} for line, message in sorted(problems, key=lambda p: p[0])[:PROBLEMS_SHOWN]],
        "ignored_columns": ignored_columns,
    }


def whole_number(value: Optional[str]) -> Optional[int]:
    return int(value) if value and re.fullmatch(r"[0-9]{1,4}", value) else None
