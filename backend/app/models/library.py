"""Library: books, their copies, and who has which copy.

Created by alembic revision ``n20270107_library``; keep the models in sync with it.
Written by ``app.services.library`` only (docs/system/domain-rules.md §16).
"""
from sqlalchemy import CheckConstraint, Column, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, text
from sqlalchemy.sql import func

from app.core.database import Base


def _ref(target: str, ondelete: str = "RESTRICT", nullable: bool = False) -> Column:
    return Column(Integer, ForeignKey(f"{target}.id", ondelete=ondelete), nullable=nullable or ondelete == "SET NULL")


class Book(Base):
    """A title in the catalogue. What is lent is one of its copies."""
    __tablename__ = "books"

    id = Column(Integer, primary_key=True)
    title = Column(String(300), nullable=False)
    authors = Column(String(300), nullable=False)
    isbn = Column(String(13), nullable=True)  # digits only (an ISBN-10 may end in X)
    publisher = Column(String(200), nullable=True)
    edition = Column(String(50), nullable=True)
    published_year = Column(Integer, nullable=True)
    category = Column(String(100), nullable=True)
    shelf = Column(String(50), nullable=True)
    price = Column(Numeric(12, 2), nullable=True)  # suggested when a copy is lost
    created_by = _ref("users", "SET NULL")
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint("price > 0", name="ck_book_price"),
        UniqueConstraint("isbn", name="uq_book_isbn"),
        Index("ix_books_title", text("lower(title)"), "id"),
        Index("ix_books_category", "category"),
    )


class BookCopy(Base):
    """One physical book with the number written on it. Whether it is lent is in ``book_loans``."""
    __tablename__ = "book_copies"

    id = Column(Integer, primary_key=True)
    book_id = _ref("books")
    number = Column(String(32), nullable=False)
    status = Column(String(16), nullable=False, server_default="held")
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint("status IN ('held', 'lost', 'withdrawn')", name="ck_book_copy_status"),
        UniqueConstraint("number", name="uq_book_copy_number"),
        Index("ix_book_copies_book", "book_id"),
    )


class BookLoan(Base):
    """A copy lent to a student or teacher. The row stays after the return and is the record of it."""
    __tablename__ = "book_loans"

    id = Column(Integer, primary_key=True)
    copy_id = _ref("book_copies")
    user_id = _ref("users")
    lent_on = Column(Date, nullable=False)
    due_on = Column(Date, nullable=False)
    renewals = Column(Integer, nullable=False, server_default="0")
    lent_by = _ref("users")
    closed_on = Column(Date, nullable=True)
    closed_by = _ref("users", "SET NULL")
    outcome = Column(String(16), nullable=True)
    # The late fine or the price of a lost book, on the student's fee account
    charge_id = _ref("fee_charges", nullable=True)
    note = Column(Text, nullable=True)  # why no fine was charged, or how the copy was lost
    reminded = Column(String(16), nullable=True)  # the last reminder sent for this due date

    __table_args__ = (
        CheckConstraint("due_on >= lent_on", name="ck_book_loan_due"),
        CheckConstraint("outcome IN ('returned', 'lost')", name="ck_book_loan_outcome"),
        CheckConstraint("(closed_on IS NULL) = (outcome IS NULL)", name="ck_book_loan_closed"),
        CheckConstraint("reminded IN ('due_soon', 'overdue')", name="ck_book_loan_reminded"),
        UniqueConstraint("charge_id", name="uq_book_loan_charge"),
        Index("uq_book_loan_open", "copy_id", unique=True, postgresql_where=text("closed_on IS NULL")),
        Index("ix_book_loans_copy", "copy_id"),
        Index("ix_book_loans_user", "user_id"),
        Index("ix_book_loans_due", "due_on", postgresql_where=text("closed_on IS NULL")),
        Index("ix_book_loans_closed", "closed_on"),
    )
