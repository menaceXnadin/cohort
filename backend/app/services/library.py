"""Library (DOMAIN_RULES §16): the only writer of ``books``, ``book_copies`` and ``book_loans``.

The catalogue lists books; what is lent is a copy with a number on it. Students and teachers borrow.
A late or lost book is charged to the student's fee account through ``fees.add_charge``; teachers have
no account and are never charged. Functions flush; the caller commits.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, NamedTuple, Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import BigInteger, and_, case, cast, func, or_, select

from app.core.clock import app_today
from app.core.sql_utils import in_ids
from app.models import (
    Book, BookCopy, BookLoan, EnhancedNotification, Faculty, FeeCharge, NotificationPriority, NotificationScope,
    NotificationType, Student, SystemSetting, Teacher, User, UserRole,
)
from app.services import fees
from app.services.domain_errors import conflict, invalid, not_found

SETTING_KEY = "library_rules"
HELD, LOST, WITHDRAWN = "held", "lost", "withdrawn"
RETURNED = "returned"
CHARGE_DUE = timedelta(days=14)  # a fine is due two weeks after it is charged
REMIND_BEFORE = timedelta(days=2)
NUMBER_LOCK = 720_116  # pg advisory lock: one librarian at a time gets the next copy numbers
MAX_COPIES = 500  # of one book
HISTORY = 50


class LibraryRules(BaseModel):
    model_config = ConfigDict(extra="forbid")
    student_books: int = Field(4, ge=1, le=100)
    student_days: int = Field(14, ge=1, le=365)
    teacher_books: int = Field(10, ge=1, le=100)
    teacher_days: int = Field(60, ge=1, le=365)
    max_renewals: int = Field(2, ge=0, le=20)
    #: For each day after the due date; 0 = no fines.
    fine_per_day: Decimal = Field(Decimal(5), ge=0, le=10_000, decimal_places=2)
    #: The most one late book costs; None = no limit.
    max_fine: Optional[Decimal] = Field(Decimal(500), gt=0, le=1_000_000, decimal_places=2)

    def to_json(self) -> dict[str, Any]:
        return {k: float(v) if isinstance(v, Decimal) else v for k, v in self.model_dump().items()}


class BookValues(NamedTuple):
    """What the office fills in; the names are the columns."""
    title: str
    authors: str
    isbn: Optional[str]
    publisher: Optional[str]
    edition: Optional[str]
    published_year: Optional[int]
    category: Optional[str]
    shelf: Optional[str]
    price: Optional[Decimal]


async def get_rules(db) -> LibraryRules:
    value = (await db.execute(select(SystemSetting.value).where(SystemSetting.key == SETTING_KEY))).scalar()
    return LibraryRules.model_validate(value) if value else LibraryRules()


async def save_rules(db, rules: LibraryRules, actor: User) -> None:
    """New days count for the next loan or renewal; the new fine also for books already late."""
    row = (await db.execute(select(SystemSetting).where(SystemSetting.key == SETTING_KEY).with_for_update())).scalars().first()
    if row is None:
        row = SystemSetting(key=SETTING_KEY, category="library", data_type="json", is_active=True,
                            description="How many books, for how long, renewals and fines")
        db.add(row)
    row.value, row.updated_by = rules.to_json(), actor.id
    await db.flush()


def _day(d: date) -> str:
    return f"{d.day} {d:%B %Y}"


# ---------------------------------------------------------------------------- catalogue


def _clean_isbn(text: Optional[str]) -> Optional[str]:
    isbn = re.sub(r"[\s-]", "", text or "").upper()
    if not isbn:
        return None
    if re.fullmatch(r"\d{9}[\dX]", isbn):
        good = sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(isbn)) % 11 == 0
    else:
        good = bool(re.fullmatch(r"\d{13}", isbn)) and sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(isbn)) % 10 == 0
    if not good:
        raise invalid("invalid_isbn", "This isn't a valid ISBN. Check the 10 or 13 digits on the back of the book, or leave it empty")
    return isbn


_open_loan = select(BookLoan.id).where(BookLoan.copy_id == BookCopy.id, BookLoan.closed_on.is_(None)).correlate(BookCopy).exists()


async def _find_book(db, book_id: int) -> Book:
    book = (await db.execute(select(Book).where(Book.id == book_id).with_for_update()
                             .execution_options(populate_existing=True))).scalars().first()
    if book is None:
        raise not_found("book")
    return book


async def save_book(db, book_id: Optional[int], values: BookValues, actor: User) -> Book:
    book = Book(created_by=actor.id) if book_id is None else await _find_book(db, book_id)
    values = values._replace(isbn=_clean_isbn(values.isbn))
    if values.published_year and values.published_year > app_today().year + 1:
        raise invalid("invalid_year", "The year of publication is in the future")
    if values.isbn:
        same = (await db.execute(select(Book.title).where(Book.isbn == values.isbn, Book.id != (book_id or 0)))).scalar()
        if same:
            raise conflict("book_exists", f'"{same}" already has this ISBN. Add copies to it instead')
    if values.category:  # "physics" joins an existing "Physics", so the filter lists it once
        known = (await db.execute(select(Book.category).where(func.lower(Book.category) == values.category.lower(),
                                                              Book.id != (book_id or 0)).limit(1))).scalar()
        values = values._replace(category=known or values.category)
    for name, value in values._asdict().items():
        setattr(book, name, value)
    db.add(book)
    await db.flush()
    return book


async def add_copies(db, book: Book, *, count: int = 0, numbers: Sequence[str] = ()) -> list[str]:
    """``numbers`` as they are on the books (at most 100), or ``count`` copies that get the next free ones."""
    await db.execute(select(func.pg_advisory_xact_lock(NUMBER_LOCK)))
    wanted = [n.strip().upper() for n in numbers if n.strip()]
    if len(set(wanted)) != len(wanted):
        raise invalid("number_twice", "A copy number is in the list twice")
    if wanted:
        taken = (await db.execute(select(BookCopy.number, Book.title).join(Book).where(BookCopy.number.in_(wanted))
                                  .order_by(BookCopy.number).limit(1))).first()
        if taken:
            raise conflict("number_exists", f'Copy {taken[0]} already exists: "{taken[1]}"')
    elif count:
        # Only short plain numbers: a scanned 13-digit barcode doesn't move the count
        plain = case((BookCopy.number.regexp_match(r"^\d{1,8}$"), cast(BookCopy.number, BigInteger)))
        last = (await db.execute(select(func.coalesce(func.max(plain), 0)))).scalar_one()
        wanted = [f"{last + i:06d}" for i in range(1, count + 1)]
    have = (await db.execute(select(func.count(BookCopy.id)).where(BookCopy.book_id == book.id))).scalar_one()
    if have + len(wanted) > MAX_COPIES:
        raise conflict("too_many_copies", f"A book can have {MAX_COPIES} copies")
    for number in wanted:
        copy = BookCopy(book_id=book.id, number=number, status=HELD)
        copy.audit_name = f"{number} of {book.title}"
        db.add(copy)
    await db.flush()
    return wanted


async def more_copies(db, book_id: int, **what: Any) -> list[str]:
    return await add_copies(db, await _find_book(db, book_id), **what)


async def delete_book(db, book_id: int) -> None:
    """Only a book nobody ever borrowed; otherwise its copies are withdrawn and the record stays."""
    book = await _find_book(db, book_id)
    copies = (await db.execute(select(BookCopy).where(BookCopy.book_id == book_id).with_for_update())).scalars().all()
    if (await db.execute(select(BookLoan.id).join(BookCopy).where(BookCopy.book_id == book_id).limit(1))).first():
        raise conflict("book_was_lent", "This book has been lent, so it stays on record. Withdraw its copies instead")
    for copy in copies:
        copy.audit_name = f"{copy.number} of {book.title}"
        await db.delete(copy)
    await db.flush()
    await db.delete(book)
    await db.flush()


async def _find_copy(db, *where: Any) -> tuple[BookCopy, Book]:
    row = (await db.execute(select(BookCopy, Book).join(Book).where(*where).with_for_update(of=BookCopy)
                            .execution_options(populate_existing=True))).first()
    if row is None:
        raise not_found("copy")
    row[0].audit_name = f"{row[0].number} of {row[1].title}"
    return row[0], row[1]


async def _loan_of(db, copy_id: int) -> Optional[BookLoan]:
    return (await db.execute(select(BookLoan).where(BookLoan.copy_id == copy_id, BookLoan.closed_on.is_(None))
                             .with_for_update().execution_options(populate_existing=True))).scalars().first()


async def set_copy_status(db, copy_id: int, status: str) -> None:
    copy, _ = await _find_copy(db, BookCopy.id == copy_id)
    if await _loan_of(db, copy_id):
        raise conflict("copy_is_lent", "This copy is lent. Take it back first, or record it as lost on the loan")
    copy.status = status
    await db.flush()


async def delete_copy(db, copy_id: int) -> None:
    """For a number typed wrong."""
    copy, _ = await _find_copy(db, BookCopy.id == copy_id)
    if (await db.execute(select(BookLoan.id).where(BookLoan.copy_id == copy_id).limit(1))).first():
        raise conflict("copy_was_lent", "This copy has been lent, so it stays on record. Withdraw it instead")
    await db.delete(copy)
    await db.flush()


def _book_view(book: Book, copies: int, available: int) -> dict[str, Any]:
    return {"id": book.id, "title": book.title, "authors": book.authors, "isbn": book.isbn, "publisher": book.publisher,
            "edition": book.edition, "published_year": book.published_year, "category": book.category, "shelf": book.shelf,
            "price": None if book.price is None else float(book.price), "copies": copies, "available": available}


async def list_books(db, *, search: Optional[str], category: Optional[str], available: bool, staff: bool,
                     skip: int, limit: int) -> dict[str, Any]:
    """The catalogue by title. Readers don't see books without a single copy left."""
    held = select(BookCopy.id).where(BookCopy.book_id == Book.id, BookCopy.status == HELD).correlate(Book)
    where = []
    if search:
        plain = re.sub(r"[\s-]", "", search).upper()
        where.append(or_(Book.title.icontains(search, autoescape=True), Book.authors.icontains(search, autoescape=True),
                         Book.isbn == plain,
                         select(BookCopy.id).where(BookCopy.book_id == Book.id, BookCopy.number == search.upper())
                         .correlate(Book).exists()))
    if category:
        where.append(Book.category == category)
    if available:
        where.append(held.where(~_open_loan).exists())
    elif not staff:
        where.append(held.exists())
    total = (await db.execute(select(func.count(Book.id)).where(*where))).scalar_one()
    books = (await db.execute(select(Book).where(*where).order_by(func.lower(Book.title), Book.id)
                              .offset(skip).limit(limit))).scalars().all()
    counts = {b: (n, free) for b, n, free in (await db.execute(
        select(BookCopy.book_id, func.count(), func.count().filter(~_open_loan))
        .where(in_ids(BookCopy.book_id, [b.id for b in books]), BookCopy.status == HELD).group_by(BookCopy.book_id))).all()}
    categories = (await db.execute(select(Book.category).where(Book.category.is_not(None)).distinct()
                                   .order_by(Book.category).limit(500))).scalars().all()
    return {"total": total, "categories": categories, "books": [_book_view(b, *counts.get(b.id, (0, 0))) for b in books]}


async def get_book(db, book_id: int) -> dict[str, Any]:
    """One book with every copy and who has it."""
    book = (await db.execute(select(Book).where(Book.id == book_id))).scalars().first()
    if book is None:
        raise not_found("book")
    rows = (await db.execute(
        select(BookCopy, BookLoan.due_on, User.full_name).outerjoin(BookLoan, and_(BookLoan.copy_id == BookCopy.id, BookLoan.closed_on.is_(None)))
        .outerjoin(User, User.id == BookLoan.user_id).where(BookCopy.book_id == book_id).order_by(BookCopy.number))).all()
    held = [due for copy, due, _ in rows if copy.status == HELD]
    return {**_book_view(book, len(held), sum(due is None for due in held)), "copy_list": [
        {"id": copy.id, "number": copy.number, "status": copy.status,
         "lent": {"to": name, "due_on": due} if due else None} for copy, due, name in rows]}


# ---------------------------------------------------------------------------- borrowers


class Borrower(NamedTuple):
    user: User
    student: Optional[Student]
    teacher: Optional[Teacher]
    faculty: Optional[str]

    @property
    def is_here(self) -> bool:
        return self.user.is_active is not False and not (self.student and self.student.graduated_on)

    def limits(self, rules: LibraryRules) -> tuple[int, int]:
        """How many books at once, and for how many days."""
        return (rules.student_books, rules.student_days) if self.student else (rules.teacher_books, rules.teacher_days)

    def view(self) -> dict[str, Any]:
        row = self.student or self.teacher
        return {"user_id": self.user.id, "name": self.user.full_name, "is_student": self.student is not None,
                "number": self.student.student_id if self.student else row.teacher_id,
                "faculty_name": self.faculty, "semester": self.student.semester if self.student else None, "is_here": self.is_here}


def _people(*columns: Any):
    return (select(*columns).select_from(User)
            .outerjoin(Student, and_(Student.user_id == User.id, User.role == UserRole.student))
            .outerjoin(Teacher, and_(Teacher.user_id == User.id, User.role == UserRole.faculty))
            .outerjoin(Faculty, Faculty.id == func.coalesce(Student.faculty_id, Teacher.faculty_id)))


_is_borrower = or_(Student.id.is_not(None), Teacher.id.is_not(None))


def _named(search: str):
    return or_(User.full_name.icontains(search, autoescape=True), Student.student_id.icontains(search, autoescape=True),
               Teacher.teacher_id.icontains(search, autoescape=True))


async def find_borrowers(db, search: str) -> list[dict[str, Any]]:
    """Students and teachers by name or ID; an exact ID (a scanned card) comes first."""
    exact = func.lower(func.coalesce(Student.student_id, Teacher.teacher_id)) == search.lower()
    rows = (await db.execute(_people(User, Student, Teacher, Faculty.name).where(
        _is_borrower, _named(search), func.coalesce(User.is_active, True), Student.graduated_on.is_(None))
        .order_by(exact.desc(), User.full_name, User.id).limit(10))).all()
    return [Borrower(*row).view() for row in rows]


async def _borrower(db, user_id: int, *, lock: bool = False) -> Borrower:
    stmt = _people(User, Student, Teacher, Faculty.name).where(User.id == user_id, _is_borrower)
    row = (await db.execute(stmt.with_for_update(of=User, key_share=True) if lock else stmt)).first()
    if row is None:
        raise not_found("borrower")
    return Borrower(*row)


async def borrower(db, user_id: int) -> dict[str, Any]:
    """Whom the desk is serving: what they have and how many more they may take."""
    who, rules = await _borrower(db, user_id), await get_rules(db)
    loans = await _loans(db, rules, BookLoan.user_id == user_id, BookLoan.closed_on.is_(None), with_borrower=True)
    return {**who.view(), "limit": who.limits(rules)[0], "loans": loans}


# ---------------------------------------------------------------------------- lending


def _late_fine(loan: BookLoan, is_student: bool, rules: LibraryRules, on: date) -> tuple[int, Decimal]:
    """Days late on a day, and what they cost."""
    days = max((on - loan.due_on).days, 0)
    fine = days * rules.fine_per_day if is_student else Decimal(0)
    return days, fine if rules.max_fine is None else min(fine, rules.max_fine)


async def lend(db, user_id: int, number: str, actor: User) -> BookLoan:
    who, rules, today = await _borrower(db, user_id, lock=True), await get_rules(db), app_today()
    name = who.user.full_name
    if not who.is_here:
        raise conflict("borrower_left", f"{name} has left, so nothing can be lent to them")
    copy, book = await _find_copy(db, BookCopy.number == number.strip().upper())
    if copy.status != HELD:
        raise conflict("copy_not_held", f"Copy {copy.number} is recorded as {copy.status}. Put it back into the library first")
    loan = await _loan_of(db, copy.id)
    if loan:
        raise conflict("copy_is_lent", f"{name} already has this copy" if loan.user_id == user_id else
                       f"Copy {copy.number} is still lent to somebody else. Take it back first")
    due_dates = (await db.execute(select(BookLoan.due_on).where(BookLoan.user_id == user_id, BookLoan.closed_on.is_(None)))).scalars().all()
    most, days = who.limits(rules)
    if any(d < today for d in due_dates):
        raise conflict("has_overdue", f"{name} has an overdue book. It has to come back first")
    if len(due_dates) >= most:
        raise conflict("limit_reached", f"{name} already has {len(due_dates)} of {most} books")
    loan = BookLoan(copy_id=copy.id, user_id=user_id, lent_on=today, due_on=today + timedelta(days=days), renewals=0, lent_by=actor.id)
    db.add(loan)
    await db.flush()
    return loan


async def renew(db, loan_id: int, *, own: Optional[User] = None) -> date:
    """A full new period from today. With ``own`` only that person's loan."""
    loan = (await db.execute(select(BookLoan).where(BookLoan.id == loan_id).with_for_update()
                             .execution_options(populate_existing=True))).scalars().first()
    if loan is None or (own and loan.user_id != own.id):
        raise not_found("loan")
    who, rules, today = await _borrower(db, loan.user_id), await get_rules(db), app_today()
    if loan.closed_on:
        raise conflict("already_closed", "This book is already back")
    if loan.due_on < today:
        raise conflict("is_overdue", "This book is overdue, so it has to come back first")
    if not who.is_here:
        raise conflict("borrower_left", f"{who.user.full_name} has left, so the loan can't be renewed")
    if loan.renewals >= rules.max_renewals:
        raise conflict("no_renewals_left", "This loan can't be renewed any more")
    due_on = today + timedelta(days=who.limits(rules)[1])
    if due_on <= loan.due_on:
        raise conflict("too_early", "Renewing now wouldn't give more time. Try again closer to the due date")
    loan.due_on, loan.renewals, loan.reminded = due_on, loan.renewals + 1, None
    await db.flush()
    return due_on


async def _close(db, loan: BookLoan, who: Borrower, actor: User, outcome: str, *, amount: Decimal, what: str, note: Optional[str]) -> None:
    if amount and who.student:
        charge = await fees.add_charge(db, who.student.id, actor, description=what[:200], amount=amount, due_on=app_today() + CHARGE_DUE)
        loan.charge_id = charge.id
    loan.closed_on, loan.closed_by, loan.outcome, loan.note = app_today(), actor.id, outcome, note
    await db.flush()


async def take_back(db, number: str, actor: User, *, fine: Optional[str] = None, note: Optional[str] = None) -> dict[str, Any]:
    """Return a copy. When it is late the desk first decides: ``fine`` is ``charge`` or ``waive`` (with a note)."""
    copy, book = await _find_copy(db, BookCopy.number == number.strip().upper())
    loan = await _loan_of(db, copy.id)
    if loan is None:
        raise conflict("not_lent", f'Copy {copy.number} of "{book.title}" isn\'t lent')
    who, rules = await _borrower(db, loan.user_id), await get_rules(db)
    days, amount = _late_fine(loan, who.student is not None, rules, app_today())
    if amount and fine is None:
        raise conflict("fine_due", f"{who.user.full_name} is {days} day{'s' if days != 1 else ''} late: Rs. {amount:,.2f}",
                       name=who.user.full_name, title=book.title, number=copy.number, days_late=days, fine=float(amount))
    if fine == "waive" and not note:
        raise invalid("note_required", "Write why no fine is charged")
    charged = amount if fine == "charge" else Decimal(0)
    await _close(db, loan, who, actor, RETURNED, amount=charged, note=note if amount and not charged else None,
                 what=f"Late return ({days} day{'s' if days != 1 else ''}): {book.title}")
    return {"title": book.title, "number": copy.number, "name": who.user.full_name, "days_late": days, "charged": float(charged)}


async def report_lost(db, loan_id: int, actor: User, *, amount: Decimal, note: Optional[str]) -> None:
    """The copy won't come back. ``amount`` is what the student pays for it; 0 charges nothing."""
    copy_id = (await db.execute(select(BookLoan.copy_id).where(BookLoan.id == loan_id))).scalar()
    if copy_id is None:
        raise not_found("loan")
    copy, book = await _find_copy(db, BookCopy.id == copy_id)
    loan = await _loan_of(db, copy_id)
    if loan is None or loan.id != loan_id:
        raise conflict("already_closed", "This loan is already closed")
    who = await _borrower(db, loan.user_id)
    if amount and not who.student:
        raise invalid("no_fee_account", "Teachers have no fee account, so nothing can be charged here")
    copy.status = LOST
    await _close(db, loan, who, actor, LOST, amount=amount, what=f"Lost library book: {book.title}", note=note)


# ---------------------------------------------------------------------------- loans


async def _loans(db, rules: LibraryRules, *where: Any, order: Sequence[Any] = (BookLoan.due_on, BookLoan.id),
                 skip: int = 0, limit: int = 200, with_borrower: bool = False) -> list[dict[str, Any]]:
    rows = (await db.execute(
        _people(BookLoan, BookCopy.number, Book, FeeCharge, User, Student, Teacher, Faculty.name)
        .join(BookLoan, BookLoan.user_id == User.id).join(BookCopy, BookCopy.id == BookLoan.copy_id).join(Book, Book.id == BookCopy.book_id)
        .outerjoin(FeeCharge, FeeCharge.id == BookLoan.charge_id).where(*where).order_by(*order).offset(skip).limit(limit))).all()
    today, out = app_today(), []
    for loan, number, book, charge, *person in rows:
        who = Borrower(*person)
        is_open = loan.closed_on is None
        days, fine = _late_fine(loan, who.student is not None, rules, loan.closed_on or today)
        if not is_open:  # what is on the account; a charge the fees office cancelled no longer counts
            fine = charge.amount if charge and charge.cancelled_at is None else Decimal(0)
        out.append({
            "id": loan.id, "book_id": book.id, "title": book.title, "authors": book.authors, "number": number,
            "lent_on": loan.lent_on, "due_on": loan.due_on, "closed_on": loan.closed_on, "outcome": loan.outcome,
            "renewals": loan.renewals, "days_late": days, "fine": float(fine),
            "can_renew": is_open and not days and who.is_here and loan.renewals < rules.max_renewals
            and today + timedelta(days=who.limits(rules)[1]) > loan.due_on,
            **({"note": loan.note, "price": None if book.price is None else float(book.price), "borrower": who.view()} if with_borrower else {}),
        })
    return out


async def list_loans(db, *, status: str, search: Optional[str], skip: int, limit: int) -> dict[str, Any]:
    """``open`` and ``overdue`` by due date; ``closed`` with the latest return first."""
    still_open, late = BookLoan.closed_on.is_(None), BookLoan.due_on < app_today()
    where = {"open": [still_open], "overdue": [still_open, late], "closed": [~still_open]}[status]
    if search:
        where.append(or_(_named(search), Book.title.icontains(search, autoescape=True), BookCopy.number == search.upper()))
    total = (await db.execute(
        _people(func.count(BookLoan.id)).join(BookLoan, BookLoan.user_id == User.id)
        .join(BookCopy, BookCopy.id == BookLoan.copy_id).join(Book, Book.id == BookCopy.book_id).where(*where))).scalar_one()
    lent, overdue = (await db.execute(select(func.count(), func.count().filter(late)).select_from(BookLoan).where(still_open))).one()
    order = (BookLoan.closed_on.desc(), BookLoan.id.desc()) if status == "closed" else (BookLoan.due_on, BookLoan.id)
    return {"total": total, "open": lent, "overdue": overdue,
            "loans": await _loans(db, await get_rules(db), *where, order=order, skip=skip, limit=limit, with_borrower=True)}


async def my_loans(db, user: User) -> dict[str, Any]:
    who, rules = await _borrower(db, user.id), await get_rules(db)
    most, days = who.limits(rules)
    mine = BookLoan.user_id == user.id
    return {
        "limit": most, "days": days, "max_renewals": rules.max_renewals,
        "fine_per_day": float(rules.fine_per_day) if who.student else 0,
        "loans": await _loans(db, rules, mine, BookLoan.closed_on.is_(None)),
        "history": await _loans(db, rules, mine, BookLoan.closed_on.is_not(None),
                                order=(BookLoan.closed_on.desc(), BookLoan.id.desc()), limit=HISTORY),
    }


# ---------------------------------------------------------------------------- reminders


async def send_reminders(db, *, batch: int = 500) -> int:
    """Tell borrowers once shortly before the due date and once after it (called by the scheduler). Commits."""
    today, sent = app_today(), 0
    late = BookLoan.due_on < today
    soon = and_(BookLoan.due_on.between(today, today + REMIND_BEFORE), BookLoan.lent_on < today)
    while True:
        rows = (await db.execute(
            _people(BookLoan, Book.title, User.role).join(BookLoan, BookLoan.user_id == User.id)
            .join(BookCopy, BookCopy.id == BookLoan.copy_id).join(Book, Book.id == BookCopy.book_id)
            .where(BookLoan.closed_on.is_(None), func.coalesce(User.is_active, True), _is_borrower,
                   or_(and_(late, BookLoan.reminded.is_distinct_from("overdue")), and_(soon, BookLoan.reminded.is_(None))))
            .order_by(BookLoan.id).limit(batch).with_for_update(of=BookLoan, skip_locked=True))).all()
        for loan, title, role in rows:
            is_late = loan.due_on < today
            loan.reminded = "overdue" if is_late else "due_soon"
            when = "today" if loan.due_on == today else f"on {_day(loan.due_on)}"
            db.add(EnhancedNotification(
                title="Library book overdue" if is_late else "Library book due soon",
                message=f'"{title}" was due on {_day(loan.due_on)}. Please bring it back.' if is_late
                else f'"{title}" is due {when}. Bring it back, or renew it on the Library page.',
                type=NotificationType.warning if is_late else NotificationType.info, priority=NotificationPriority.medium,
                sender_id=loan.lent_by, sender_name="Library", is_active=True, scope=NotificationScope.individual,
                target_user_id=loan.user_id, action_url="/student/library" if role == UserRole.student else "/teacher/library"))
        await db.commit()
        sent += len(rows)
        if len(rows) < batch:
            return sent
