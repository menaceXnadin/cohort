"""Hostels: rooms, who lives in them, and the monthly fees charged for it.

Created by alembic revision ``o20270108_hostel``; keep the models in sync with it.
Written by ``app.services.hostel`` only (docs/system/domain-rules.md §17).
"""
from sqlalchemy import Boolean, CheckConstraint, Column, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, text
from sqlalchemy.sql import func

from app.core.database import Base


def _ref(target: str, ondelete: str = "RESTRICT") -> Column:
    return Column(Integer, ForeignKey(f"{target}.id", ondelete=ondelete), nullable=ondelete == "SET NULL")


class Hostel(Base):
    __tablename__ = "hostels"

    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    # Shown to the office, not enforced: students' gender isn't stored
    residents = Column(String(16), nullable=False, server_default="everyone")
    address = Column(String(300), nullable=True)
    warden_name = Column(String(255), nullable=True)
    warden_phone = Column(String(20), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint("residents IN ('women', 'men', 'everyone')", name="ck_hostel_residents"),
        Index("uq_hostel_name", text("lower(name)"), unique=True),
    )


class HostelRoom(Base):
    __tablename__ = "hostel_rooms"

    id = Column(Integer, primary_key=True)
    hostel_id = _ref("hostels")
    number = Column(String(20), nullable=False)
    floor = Column(String(20), nullable=True)
    beds = Column(Integer, nullable=False)
    monthly_fee = Column(Numeric(12, 2), nullable=True)  # per person; NULL = nothing is charged
    in_use = Column(Boolean, nullable=False, server_default=text("true"))

    __table_args__ = (
        CheckConstraint("beds BETWEEN 1 AND 50", name="ck_hostel_room_beds"),
        CheckConstraint("monthly_fee > 0", name="ck_hostel_room_fee"),
        Index("uq_hostel_room", "hostel_id", text("lower(number)"), unique=True),
    )


class HostelStay(Base):
    """A student's bed in a room. It takes the bed from when it is given until the student moves out."""
    __tablename__ = "hostel_stays"

    id = Column(Integer, primary_key=True)
    room_id = _ref("hostel_rooms")
    student_id = _ref("students")
    moved_in = Column(Date, nullable=False)
    moved_out = Column(Date, nullable=True)
    created_by = _ref("users", "SET NULL")
    ended_by = _ref("users", "SET NULL")
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint("moved_out >= moved_in", name="ck_hostel_stay_dates"),
        Index("uq_hostel_stay_open", "student_id", unique=True, postgresql_where=text("moved_out IS NULL")),
        Index("ix_hostel_stays_room", "room_id"),
        Index("ix_hostel_stays_student", "student_id"),
        Index("ix_hostel_stays_in", "moved_in"),
    )


class HostelBill(Base):
    """One hostel's fees of one month. Charging again adds those who weren't charged yet."""
    __tablename__ = "hostel_bills"

    id = Column(Integer, primary_key=True)
    hostel_id = _ref("hostels")
    month = Column(Date, nullable=False)
    due_on = Column(Date, nullable=False)
    created_by = _ref("users", "SET NULL")
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint("EXTRACT(day FROM month) = 1", name="ck_hostel_bill_month"),
        UniqueConstraint("hostel_id", "month", name="uq_hostel_bill"),
    )


class HostelBillLine(Base):
    """One student on a bill. A student pays one hostel fee a month, wherever they moved."""
    __tablename__ = "hostel_bill_lines"

    id = Column(Integer, primary_key=True)
    bill_id = _ref("hostel_bills", "CASCADE")
    student_id = _ref("students")
    month = Column(Date, nullable=False)
    charge_id = _ref("fee_charges")

    __table_args__ = (
        UniqueConstraint("student_id", "month", name="uq_hostel_bill_line"),
        UniqueConstraint("charge_id", name="uq_hostel_bill_charge"),
        Index("ix_hostel_bill_lines_bill", "bill_id"),
    )
