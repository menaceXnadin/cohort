"""Library: books, copies and loans.

Revision ID: n20270107_library
Revises: m20270106_admissions
Create Date: 2026-12-25
"""
import sqlalchemy as sa
from alembic import op


revision = "n20270107_library"
down_revision = "m20270106_admissions"
branch_labels = None
depends_on = None


def _ref(name: str, target: str, ondelete: str = "RESTRICT", nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.Integer, sa.ForeignKey(f"{target}.id", ondelete=ondelete), nullable=nullable or ondelete == "SET NULL")


def _now(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()"))


def upgrade() -> None:
    op.create_table(
        "books",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("authors", sa.String(300), nullable=False),
        sa.Column("isbn", sa.String(13)),
        sa.Column("publisher", sa.String(200)),
        sa.Column("edition", sa.String(50)),
        sa.Column("published_year", sa.Integer),
        sa.Column("category", sa.String(100)),
        sa.Column("shelf", sa.String(50)),
        sa.Column("price", sa.Numeric(12, 2)),
        _ref("created_by", "users", "SET NULL"),
        _now("created_at"),
        sa.CheckConstraint("price > 0", name="ck_book_price"),
        sa.UniqueConstraint("isbn", name="uq_book_isbn"),
    )
    op.create_index("ix_books_title", "books", [sa.text("lower(title)"), "id"])
    op.create_index("ix_books_category", "books", ["category"])
    op.create_table(
        "book_copies",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("book_id", "books"),
        sa.Column("number", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="held"),
        _now("created_at"),
        sa.CheckConstraint("status IN ('held', 'lost', 'withdrawn')", name="ck_book_copy_status"),
        sa.UniqueConstraint("number", name="uq_book_copy_number"),
    )
    op.create_index("ix_book_copies_book", "book_copies", ["book_id"])
    op.create_table(
        "book_loans",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("copy_id", "book_copies"),
        _ref("user_id", "users"),
        sa.Column("lent_on", sa.Date, nullable=False),
        sa.Column("due_on", sa.Date, nullable=False),
        sa.Column("renewals", sa.Integer, nullable=False, server_default="0"),
        _ref("lent_by", "users"),
        sa.Column("closed_on", sa.Date),
        _ref("closed_by", "users", "SET NULL"),
        sa.Column("outcome", sa.String(16)),
        _ref("charge_id", "fee_charges", nullable=True),
        sa.Column("note", sa.Text),
        sa.Column("reminded", sa.String(16)),
        sa.CheckConstraint("due_on >= lent_on", name="ck_book_loan_due"),
        sa.CheckConstraint("outcome IN ('returned', 'lost')", name="ck_book_loan_outcome"),
        sa.CheckConstraint("(closed_on IS NULL) = (outcome IS NULL)", name="ck_book_loan_closed"),
        sa.CheckConstraint("reminded IN ('due_soon', 'overdue')", name="ck_book_loan_reminded"),
        sa.UniqueConstraint("charge_id", name="uq_book_loan_charge"),
    )
    still_open = sa.text("closed_on IS NULL")
    op.create_index("uq_book_loan_open", "book_loans", ["copy_id"], unique=True, postgresql_where=still_open)
    op.create_index("ix_book_loans_copy", "book_loans", ["copy_id"])
    op.create_index("ix_book_loans_user", "book_loans", ["user_id"])
    op.create_index("ix_book_loans_due", "book_loans", ["due_on"], postgresql_where=still_open)
    op.create_index("ix_book_loans_closed", "book_loans", ["closed_on"])
    # Who already decides what admins may do gets it, and can pass it on.
    op.execute("""
        UPDATE admins SET permissions = array_append(permissions, 'manage_library')
        WHERE 'manage_admins' = ANY(permissions) AND NOT 'manage_library' = ANY(permissions)
    """)


def downgrade() -> None:
    op.execute("UPDATE admins SET permissions = array_remove(permissions, 'manage_library')")
    for table in ("book_loans", "book_copies", "books"):
        op.drop_table(table)
