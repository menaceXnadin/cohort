"""Fees: what a class pays, what each student is charged, and the payments received.

Created by alembic revision ``k20270104_fees``; keep the models in sync with it.
Written by ``app.services.fees`` only (docs/system/domain-rules.md §13).
"""
from sqlalchemy import CheckConstraint, Column, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, Uuid, text
from sqlalchemy.sql import func

from app.core.database import Base


def _ref(target: str, ondelete: str = "RESTRICT", **kw) -> Column:
    return Column(Integer, ForeignKey(f"{target}.id", ondelete=ondelete), nullable=ondelete == "SET NULL", **kw)


class Fee(Base):
    """A fee of one class (faculty and semester) in one term. Students owe it once they are charged."""
    __tablename__ = "fees"

    id = Column(Integer, primary_key=True)
    term_id = _ref("semester_configurations")
    faculty_id = _ref("faculties")
    semester = Column(Integer, nullable=False)
    name = Column(String(100), nullable=False)
    amount = Column(Numeric(12, 2), nullable=False)
    due_on = Column(Date, nullable=False)
    created_by = _ref("users", "SET NULL")
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_fee_amount"),
        Index("uq_fee_class_name", "term_id", "faculty_id", "semester", text("lower(name)"), unique=True),
        Index("ix_fees_faculty", "faculty_id"),
    )


class FeeCharge(Base):
    """An amount one student owes; a discount is a negative one. Never deleted, only cancelled."""
    __tablename__ = "fee_charges"

    id = Column(Integer, primary_key=True)
    student_id = _ref("students")
    # NULL: added for this student alone, or the fee was deleted after its charges were cancelled
    fee_id = _ref("fees", "SET NULL")
    description = Column(String(200), nullable=False)
    amount = Column(Numeric(12, 2), nullable=False)
    due_on = Column(Date, nullable=True)
    created_by = _ref("users", "SET NULL")
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    cancelled_at = Column(DateTime(timezone=True), nullable=True)
    cancelled_by = _ref("users", "SET NULL")
    cancel_reason = Column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("amount <> 0", name="ck_fee_charge_amount"),
        CheckConstraint("(amount > 0) = (due_on IS NOT NULL)", name="ck_fee_charge_due"),
        CheckConstraint("(cancelled_at IS NULL) = (cancel_reason IS NULL)", name="ck_fee_charge_cancelled"),
        Index("ix_fee_charges_student", "student_id"),
        Index("uq_fee_charge_once", "fee_id", "student_id", unique=True, postgresql_where=text("cancelled_at IS NULL")),
    )


class FeePayment(Base):
    """Money received from a student, with a receipt number. Never changed or deleted, only cancelled."""
    __tablename__ = "fee_payments"

    id = Column(Integer, primary_key=True)
    receipt_no = Column(Integer, nullable=False)
    student_id = _ref("students")
    amount = Column(Numeric(12, 2), nullable=False)
    method = Column(String(16), nullable=False)
    reference = Column(String(100), nullable=True)
    paid_on = Column(Date, nullable=False)
    # Made by the form, so that sending it twice records one payment
    request_id = Column(Uuid, nullable=False)
    received_by = _ref("users", "SET NULL")
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    cancelled_at = Column(DateTime(timezone=True), nullable=True)
    cancelled_by = _ref("users", "SET NULL")
    cancel_reason = Column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_fee_payment_amount"),
        CheckConstraint("method IN ('cash', 'bank', 'online', 'cheque', 'other')", name="ck_fee_payment_method"),
        CheckConstraint("(cancelled_at IS NULL) = (cancel_reason IS NULL)", name="ck_fee_payment_cancelled"),
        UniqueConstraint("receipt_no", name="uq_fee_payment_receipt"),
        UniqueConstraint("request_id", name="uq_fee_payment_request"),
        Index("ix_fee_payments_student", "student_id"),
        Index("ix_fee_payments_paid_on", "paid_on"),
    )
