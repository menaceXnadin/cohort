"""Fees of classes, charges to students, and payments with receipts.

Revision ID: k20270104_fees
Revises: j20270103_assignments
Create Date: 2026-12-25
"""
import sqlalchemy as sa
from alembic import op


revision = "k20270104_fees"
down_revision = "j20270103_assignments"
branch_labels = None
depends_on = None


def _ref(name: str, target: str, ondelete: str = "RESTRICT") -> sa.Column:
    return sa.Column(name, sa.Integer, sa.ForeignKey(f"{target}.id", ondelete=ondelete), nullable=ondelete == "SET NULL")


def _created() -> sa.Column:
    return sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()"))


def _cancelled() -> list[sa.Column]:
    return [sa.Column("cancelled_at", sa.DateTime(timezone=True)), _ref("cancelled_by", "users", "SET NULL"),
            sa.Column("cancel_reason", sa.Text)]


def upgrade() -> None:
    op.create_table(
        "fees",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("term_id", "semester_configurations"),
        _ref("faculty_id", "faculties"),
        sa.Column("semester", sa.Integer, nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("due_on", sa.Date, nullable=False),
        _ref("created_by", "users", "SET NULL"),
        _created(),
        sa.CheckConstraint("amount > 0", name="ck_fee_amount"),
    )
    op.create_index("uq_fee_class_name", "fees", ["term_id", "faculty_id", "semester", sa.text("lower(name)")], unique=True)
    op.create_index("ix_fees_faculty", "fees", ["faculty_id"])
    op.create_table(
        "fee_charges",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("student_id", "students"),
        _ref("fee_id", "fees", "SET NULL"),
        sa.Column("description", sa.String(200), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("due_on", sa.Date),
        _ref("created_by", "users", "SET NULL"),
        _created(),
        *_cancelled(),
        sa.CheckConstraint("amount <> 0", name="ck_fee_charge_amount"),
        sa.CheckConstraint("(amount > 0) = (due_on IS NOT NULL)", name="ck_fee_charge_due"),
        sa.CheckConstraint("(cancelled_at IS NULL) = (cancel_reason IS NULL)", name="ck_fee_charge_cancelled"),
    )
    op.create_index("ix_fee_charges_student", "fee_charges", ["student_id"])
    op.create_index("uq_fee_charge_once", "fee_charges", ["fee_id", "student_id"], unique=True,
                    postgresql_where=sa.text("cancelled_at IS NULL"))
    op.create_table(
        "fee_payments",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("receipt_no", sa.Integer, nullable=False),
        _ref("student_id", "students"),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("method", sa.String(16), nullable=False),
        sa.Column("reference", sa.String(100)),
        sa.Column("paid_on", sa.Date, nullable=False),
        sa.Column("request_id", sa.Uuid, nullable=False),
        _ref("received_by", "users", "SET NULL"),
        _created(),
        *_cancelled(),
        sa.CheckConstraint("amount > 0", name="ck_fee_payment_amount"),
        sa.CheckConstraint("method IN ('cash', 'bank', 'online', 'cheque', 'other')", name="ck_fee_payment_method"),
        sa.CheckConstraint("(cancelled_at IS NULL) = (cancel_reason IS NULL)", name="ck_fee_payment_cancelled"),
        sa.UniqueConstraint("receipt_no", name="uq_fee_payment_receipt"),
        sa.UniqueConstraint("request_id", name="uq_fee_payment_request"),
    )
    op.create_index("ix_fee_payments_student", "fee_payments", ["student_id"])
    op.create_index("ix_fee_payments_paid_on", "fee_payments", ["paid_on"])
    # Money is new here: only those who already decide what admins may do get it, and can pass it on.
    op.execute("""
        UPDATE admins SET permissions = array_append(permissions, 'manage_fees')
        WHERE 'manage_admins' = ANY(permissions) AND NOT 'manage_fees' = ANY(permissions)
    """)


def downgrade() -> None:
    op.execute("UPDATE admins SET permissions = array_remove(permissions, 'manage_fees')")
    for table in ("fee_payments", "fee_charges", "fees"):
        op.drop_table(table)
