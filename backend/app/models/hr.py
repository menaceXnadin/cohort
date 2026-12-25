"""Staff records, contracts and monthly salaries.

Created by alembic revision ``p20270109_hr``; keep the models in sync with it.
Written by ``app.services.hr`` (people, contracts) and ``app.services.payroll`` (salaries) only
(docs/system/domain-rules.md §18).
"""
from sqlalchemy import CheckConstraint, Column, Date, DateTime, ForeignKey, Index, Integer, LargeBinary, Numeric, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from app.core.database import Base


def _ref(target: str, ondelete: str = "RESTRICT") -> Column:
    return Column(Integer, ForeignKey(f"{target}.id", ondelete=ondelete), nullable=ondelete == "SET NULL")


class Staff(Base):
    """Somebody who works here: a teacher or admin with an account, or a person without one."""
    __tablename__ = "staff"

    id = Column(Integer, primary_key=True)
    number = Column(String(32), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    full_name = Column(String(255), nullable=True)  # only without an account; otherwise the account has the name
    phone = Column(String(20), nullable=True)
    home_address = Column(String(300), nullable=True)
    emergency_contact = Column(String(300), nullable=True)
    pan_number = Column(String(20), nullable=True)
    bank_name = Column(String(100), nullable=True)
    bank_account = Column(String(40), nullable=True)
    photo_at = Column(DateTime(timezone=True), nullable=True)  # when the photo (staff_photos) was added
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint("num_nonnulls(user_id, full_name) = 1", name="ck_staff_name"),
        UniqueConstraint("user_id", name="uq_staff_user"),
        Index("uq_staff_number", text("lower(number)"), unique=True),
    )


class StaffPhoto(Base):
    """For the ID card. Apart from ``staff`` so that lists never load it."""
    __tablename__ = "staff_photos"

    staff_id = Column(Integer, ForeignKey("staff.id", ondelete="CASCADE"), primary_key=True, autoincrement=False)
    image = Column(LargeBinary, nullable=False)  # JPEG
    uploaded_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class StaffContract(Base):
    """What somebody works as and earns from one day to another. New terms are a new contract."""
    __tablename__ = "staff_contracts"

    id = Column(Integer, primary_key=True)
    staff_id = _ref("staff")
    kind = Column(String(16), nullable=False)
    job_title = Column(String(100), nullable=False)
    department = Column(String(100), nullable=True)
    starts_on = Column(Date, nullable=False)
    ends_on = Column(Date, nullable=True)  # the last day; NULL = no end agreed
    basic_salary = Column(Numeric(12, 2), nullable=False)  # a month
    pay_items = Column(JSONB, nullable=False, server_default=text("'[]'"))  # [{label, amount}], a deduction is negative
    note = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint("kind IN ('permanent', 'fixed_term', 'part_time')", name="ck_staff_contract_kind"),
        CheckConstraint("kind <> 'fixed_term' OR ends_on IS NOT NULL", name="ck_staff_contract_end"),
        CheckConstraint("ends_on >= starts_on", name="ck_staff_contract_dates"),
        CheckConstraint("basic_salary >= 0", name="ck_staff_contract_salary"),
        Index("ix_staff_contracts_staff", "staff_id", "starts_on"),
    )


class PayRun(Base):
    """The salaries of one month. A draft is calculated when it is opened; the payslips are written when it is finished."""
    __tablename__ = "pay_runs"

    id = Column(Integer, primary_key=True)
    month = Column(Date, nullable=False)
    status = Column(String(16), nullable=False, server_default="draft")
    paid_on = Column(Date, nullable=True)
    created_by = _ref("users", "SET NULL")
    finished_by = _ref("users", "SET NULL")
    finished_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint("status IN ('draft', 'final')", name="ck_pay_run_status"),
        CheckConstraint("EXTRACT(day FROM month) = 1", name="ck_pay_run_month"),
        CheckConstraint("paid_on IS NULL OR status = 'final'", name="ck_pay_run_paid"),
        UniqueConstraint("month", name="uq_pay_run_month"),
    )


class PayExtra(Base):
    """Something added to or taken off one person's pay in one month only."""
    __tablename__ = "pay_extras"

    id = Column(Integer, primary_key=True)
    run_id = _ref("pay_runs")
    staff_id = _ref("staff")
    label = Column(String(100), nullable=False)
    pay_amount = Column(Numeric(12, 2), nullable=False)
    created_by = _ref("users", "SET NULL")
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint("pay_amount <> 0", name="ck_pay_extra_amount"),
        Index("ix_pay_extras_run", "run_id", "staff_id"),
        Index("ix_pay_extras_staff", "staff_id"),
    )


class Payslip(Base):
    """One person's pay of one month, with everything as it was that day."""
    __tablename__ = "payslips"

    id = Column(Integer, primary_key=True)
    run_id = _ref("pay_runs")
    staff_id = _ref("staff")
    number = Column(String(32), nullable=False)
    name = Column(String(255), nullable=False)
    job_title = Column(String(100), nullable=True)
    department = Column(String(100), nullable=True)
    pan_number = Column(String(20), nullable=True)
    bank_name = Column(String(100), nullable=True)
    bank_account = Column(String(40), nullable=True)
    lines = Column(JSONB, nullable=False)  # [{label, amount}]
    gross = Column(Numeric(12, 2), nullable=False)
    deductions = Column(Numeric(12, 2), nullable=False)
    net = Column(Numeric(12, 2), nullable=False)

    __table_args__ = (
        CheckConstraint("net = gross - deductions AND net >= 0", name="ck_payslip_net"),
        UniqueConstraint("run_id", "staff_id", name="uq_payslip"),
        Index("ix_payslips_staff", "staff_id"),
    )
