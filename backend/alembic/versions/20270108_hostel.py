"""Hostels: rooms, stays and monthly bills.

Revision ID: o20270108_hostel
Revises: n20270107_library
Create Date: 2026-12-25
"""
import sqlalchemy as sa
from alembic import op


revision = "o20270108_hostel"
down_revision = "n20270107_library"
branch_labels = None
depends_on = None


def _ref(name: str, target: str, ondelete: str = "RESTRICT") -> sa.Column:
    return sa.Column(name, sa.Integer, sa.ForeignKey(f"{target}.id", ondelete=ondelete), nullable=ondelete == "SET NULL")


def _now(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()"))


def upgrade() -> None:
    op.create_table(
        "hostels",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("residents", sa.String(16), nullable=False, server_default="everyone"),
        sa.Column("address", sa.String(300)),
        sa.Column("warden_name", sa.String(255)),
        sa.Column("warden_phone", sa.String(20)),
        _now("created_at"),
        sa.CheckConstraint("residents IN ('women', 'men', 'everyone')", name="ck_hostel_residents"),
    )
    op.create_index("uq_hostel_name", "hostels", [sa.text("lower(name)")], unique=True)
    op.create_table(
        "hostel_rooms",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("hostel_id", "hostels"),
        sa.Column("number", sa.String(20), nullable=False),
        sa.Column("floor", sa.String(20)),
        sa.Column("beds", sa.Integer, nullable=False),
        sa.Column("monthly_fee", sa.Numeric(12, 2)),
        sa.Column("in_use", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.CheckConstraint("beds BETWEEN 1 AND 50", name="ck_hostel_room_beds"),
        sa.CheckConstraint("monthly_fee > 0", name="ck_hostel_room_fee"),
    )
    op.create_index("uq_hostel_room", "hostel_rooms", ["hostel_id", sa.text("lower(number)")], unique=True)
    op.create_table(
        "hostel_stays",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("room_id", "hostel_rooms"),
        _ref("student_id", "students"),
        sa.Column("moved_in", sa.Date, nullable=False),
        sa.Column("moved_out", sa.Date),
        _ref("created_by", "users", "SET NULL"),
        _ref("ended_by", "users", "SET NULL"),
        _now("created_at"),
        sa.CheckConstraint("moved_out >= moved_in", name="ck_hostel_stay_dates"),
    )
    op.create_index("uq_hostel_stay_open", "hostel_stays", ["student_id"], unique=True, postgresql_where=sa.text("moved_out IS NULL"))
    op.create_index("ix_hostel_stays_room", "hostel_stays", ["room_id"])
    op.create_index("ix_hostel_stays_student", "hostel_stays", ["student_id"])
    op.create_index("ix_hostel_stays_in", "hostel_stays", ["moved_in"])
    op.create_table(
        "hostel_bills",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("hostel_id", "hostels"),
        sa.Column("month", sa.Date, nullable=False),
        sa.Column("due_on", sa.Date, nullable=False),
        _ref("created_by", "users", "SET NULL"),
        _now("created_at"),
        sa.CheckConstraint("EXTRACT(day FROM month) = 1", name="ck_hostel_bill_month"),
        sa.UniqueConstraint("hostel_id", "month", name="uq_hostel_bill"),
    )
    op.create_table(
        "hostel_bill_lines",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("bill_id", "hostel_bills", "CASCADE"),
        _ref("student_id", "students"),
        sa.Column("month", sa.Date, nullable=False),
        _ref("charge_id", "fee_charges"),
        sa.UniqueConstraint("student_id", "month", name="uq_hostel_bill_line"),
        sa.UniqueConstraint("charge_id", name="uq_hostel_bill_charge"),
    )
    op.create_index("ix_hostel_bill_lines_bill", "hostel_bill_lines", ["bill_id"])
    # Who already decides what admins may do gets it, and can pass it on.
    op.execute("""
        UPDATE admins SET permissions = array_append(permissions, 'manage_hostel')
        WHERE 'manage_admins' = ANY(permissions) AND NOT 'manage_hostel' = ANY(permissions)
    """)


def downgrade() -> None:
    op.execute("UPDATE admins SET permissions = array_remove(permissions, 'manage_hostel')")
    for table in ("hostel_bill_lines", "hostel_bills", "hostel_stays", "hostel_rooms", "hostels"):
        op.drop_table(table)
