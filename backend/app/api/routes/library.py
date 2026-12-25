"""Library: catalogue, lending desk, loans and rules (DOMAIN_RULES §16).

Everybody signed in (not guardians) sees the catalogue, and borrowers their own loans. The rest,
also who has which book, needs ``manage_library``.
"""
from decimal import Decimal
from typing import Annotated, List, Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, has_role, require_permission, require_roles
from app.core import permissions
from app.core.database import get_db
from app.models import User
from app.services import library
from app.services.domain_errors import DomainError
from app.services.library import BookValues, LibraryRules

router = APIRouter(prefix="/library", tags=["library"])

manage_library = require_permission(permissions.MANAGE_LIBRARY)
borrower_role = require_roles("student", "teacher")
Number = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32, pattern=r"^[\w./-]+$")]
Note = Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]]


def _words(longest: int):
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=longest)]


def _maybe(longest: int):
    return Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=longest)]]


class BookBody(BaseModel):
    title: _words(300)
    authors: _words(300)
    isbn: _maybe(20) = None
    publisher: _maybe(200) = None
    edition: _maybe(50) = None
    published_year: Optional[int] = Field(None, ge=1000, le=9999)
    category: _maybe(100) = None
    shelf: _maybe(50) = None
    price: Optional[Decimal] = Field(None, gt=0, le=10_000_000, decimal_places=2)

    def values(self) -> BookValues:
        return BookValues(**{name: getattr(self, name) or None for name in BookValues._fields})


class CopiesBody(BaseModel):
    """Numbers already on the books, or how many copies need one."""
    count: int = Field(0, ge=0, le=100)
    numbers: List[Number] = Field(default_factory=list, max_length=100)


class MoreCopiesBody(CopiesBody):
    @model_validator(mode="after")
    def _something(self):
        if bool(self.count) == bool(self.numbers):
            raise ValueError("Send either count or numbers")
        return self


class NewBookBody(BookBody, CopiesBody):
    pass


class CopyBody(BaseModel):
    status: Literal["held", "lost", "withdrawn"]


class LoanBody(BaseModel):
    user_id: int
    number: Number


class ReturnBody(BaseModel):
    number: Number
    fine: Optional[Literal["charge", "waive"]] = None
    note: Note = None


class LostBody(BaseModel):
    amount: Decimal = Field(ge=0, le=10_000_000, decimal_places=2)
    note: Note = None


async def _commit(db: AsyncSession, change):
    """Run a change and commit it; a refused one leaves nothing behind."""
    try:
        result = await change
        await db.commit()
        return result
    except DomainError as err:
        await db.rollback()
        raise err.to_http_exception()


async def _read(result):
    try:
        return await result
    except DomainError as err:
        raise err.to_http_exception()


@router.get("/books")
async def list_books(search: Optional[str] = Query(None, max_length=100), category: Optional[str] = Query(None, max_length=100),
                     available: bool = False, skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                     user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """The catalogue, with how many copies there are and how many are in."""
    return await library.list_books(db, search=(search or "").strip() or None, category=category, available=available,
                                    staff=has_role(user, "admin"), skip=skip, limit=limit)


@router.post("/books")
async def add_book(body: NewBookBody, admin: User = Depends(manage_library), db: AsyncSession = Depends(get_db)):
    async def add():
        book = await library.save_book(db, None, body.values(), admin)
        return {"id": book.id, "numbers": await library.add_copies(db, book, count=body.count, numbers=body.numbers)}
    return await _commit(db, add())


@router.get("/books/{book_id}")
async def get_book(book_id: int, _: User = Depends(manage_library), db: AsyncSession = Depends(get_db)):
    """One book with its copies and who has them."""
    return await _read(library.get_book(db, book_id))


@router.put("/books/{book_id}")
async def change_book(book_id: int, body: BookBody, admin: User = Depends(manage_library), db: AsyncSession = Depends(get_db)):
    await _commit(db, library.save_book(db, book_id, body.values(), admin))
    return {"id": book_id}


@router.delete("/books/{book_id}")
async def delete_book(book_id: int, _: User = Depends(manage_library), db: AsyncSession = Depends(get_db)):
    await _commit(db, library.delete_book(db, book_id))
    return {"message": "Book deleted"}


@router.post("/books/{book_id}/copies")
async def add_copies(book_id: int, body: MoreCopiesBody, _: User = Depends(manage_library), db: AsyncSession = Depends(get_db)):
    return {"numbers": await _commit(db, library.more_copies(db, book_id, count=body.count, numbers=body.numbers))}


@router.put("/copies/{copy_id}")
async def set_copy_status(copy_id: int, body: CopyBody, _: User = Depends(manage_library), db: AsyncSession = Depends(get_db)):
    await _commit(db, library.set_copy_status(db, copy_id, body.status))
    return {"id": copy_id}


@router.delete("/copies/{copy_id}")
async def delete_copy(copy_id: int, _: User = Depends(manage_library), db: AsyncSession = Depends(get_db)):
    await _commit(db, library.delete_copy(db, copy_id))
    return {"message": "Copy deleted"}


@router.get("/borrowers")
async def find_borrowers(search: str = Query(min_length=1, max_length=100), _: User = Depends(manage_library),
                         db: AsyncSession = Depends(get_db)):
    """Up to 10 students and teachers by name or ID."""
    return {"borrowers": await library.find_borrowers(db, search.strip())}


@router.get("/borrowers/{user_id}")
async def get_borrower(user_id: int, _: User = Depends(manage_library), db: AsyncSession = Depends(get_db)):
    return await _read(library.borrower(db, user_id))


@router.get("/loans")
async def list_loans(status: Literal["open", "overdue", "closed"] = "open", search: Optional[str] = Query(None, max_length=100),
                     skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
                     _: User = Depends(manage_library), db: AsyncSession = Depends(get_db)):
    return await library.list_loans(db, status=status, search=(search or "").strip() or None, skip=skip, limit=limit)


@router.post("/loans")
async def lend(body: LoanBody, admin: User = Depends(manage_library), db: AsyncSession = Depends(get_db)):
    loan = await _commit(db, library.lend(db, body.user_id, body.number, admin))
    return {"id": loan.id, "due_on": loan.due_on}


@router.post("/loans/{loan_id}/renew")
async def renew(loan_id: int, _: User = Depends(manage_library), db: AsyncSession = Depends(get_db)):
    return {"due_on": await _commit(db, library.renew(db, loan_id))}


@router.post("/loans/{loan_id}/lost")
async def report_lost(loan_id: int, body: LostBody, admin: User = Depends(manage_library), db: AsyncSession = Depends(get_db)):
    await _commit(db, library.report_lost(db, loan_id, admin, amount=body.amount, note=body.note or None))
    return {"message": "Recorded as lost"}


@router.post("/returns")
async def take_back(body: ReturnBody, admin: User = Depends(manage_library), db: AsyncSession = Depends(get_db)):
    """409 ``fine_due`` when it is late: send it again with ``fine`` set."""
    return await _commit(db, library.take_back(db, body.number, admin, fine=body.fine, note=body.note or None))


@router.get("/me")
async def my_loans(user: User = Depends(borrower_role), db: AsyncSession = Depends(get_db)):
    return await _read(library.my_loans(db, user))


@router.post("/me/loans/{loan_id}/renew")
async def renew_own(loan_id: int, user: User = Depends(borrower_role), db: AsyncSession = Depends(get_db)):
    return {"due_on": await _commit(db, library.renew(db, loan_id, own=user))}


@router.get("/rules")
async def get_rules(_: User = Depends(manage_library), db: AsyncSession = Depends(get_db)):
    return (await library.get_rules(db)).to_json()


@router.put("/rules")
async def save_rules(rules: LibraryRules, admin: User = Depends(manage_library), db: AsyncSession = Depends(get_db)):
    await _commit(db, library.save_rules(db, rules, admin))
    return rules.to_json()
