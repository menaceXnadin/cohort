"""HR: staff records, contracts, monthly salaries, and leave of staff who aren't teachers.

Revision ID: p20270109_hr
Revises: o20270108_hostel
Create Date: 2026-12-25
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB


revision = "p20270109_hr"
down_revision = "o20270108_hostel"
branch_labels = None
depends_on = None


def _ref(name: str, target: str, ondelete: str = "RESTRICT") -> sa.Column:
    return sa.Column(name, sa.Integer, sa.ForeignKey(f"{target}.id", ondelete=ondelete), nullable=ondelete == "SET NULL")


def _now(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()"))


def upgrade() -> None:
    op.create_table(
        "staff",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("number", sa.String(32), nullable=False),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="RESTRICT")),
        sa.Column("full_name", sa.String(255)),
        sa.Column("phone", sa.String(20)),
        sa.Column("home_address", sa.String(300)),
        sa.Column("emergency_contact", sa.String(300)),
        sa.Column("pan_number", sa.String(20)),
        sa.Column("bank_name", sa.String(100)),
        sa.Column("bank_account", sa.String(40)),
        _now("created_at"),
        sa.CheckConstraint("num_nonnulls(user_id, full_name) = 1", name="ck_staff_name"),
        sa.UniqueConstraint("user_id", name="uq_staff_user"),
    )
    op.create_index("uq_staff_number", "staff", [sa.text("lower(number)")], unique=True)
    op.create_table(
        "staff_contracts",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("staff_id", "staff"),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("job_title", sa.String(100), nullable=False),
        sa.Column("department", sa.String(100)),
        sa.Column("starts_on", sa.Date, nullable=False),
        sa.Column("ends_on", sa.Date),
        sa.Column("basic_salary", sa.Numeric(12, 2), nullable=False),
        sa.Column("pay_items", JSONB, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("note", sa.Text),
        _now("created_at"),
        sa.CheckConstraint("kind IN ('permanent', 'fixed_term', 'part_time')", name="ck_staff_contract_kind"),
        sa.CheckConstraint("kind <> 'fixed_term' OR ends_on IS NOT NULL", name="ck_staff_contract_end"),
        sa.CheckConstraint("ends_on >= starts_on", name="ck_staff_contract_dates"),
        sa.CheckConstraint("basic_salary >= 0", name="ck_staff_contract_salary"),
    )
    op.create_index("ix_staff_contracts_staff", "staff_contracts", ["staff_id", "starts_on"])
    op.create_table(
        "pay_runs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("month", sa.Date, nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("paid_on", sa.Date),
        _ref("created_by", "users", "SET NULL"),
        _ref("finished_by", "users", "SET NULL"),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        _now("created_at"),
        sa.CheckConstraint("status IN ('draft', 'final')", name="ck_pay_run_status"),
        sa.CheckConstraint("EXTRACT(day FROM month) = 1", name="ck_pay_run_month"),
        sa.CheckConstraint("paid_on IS NULL OR status = 'final'", name="ck_pay_run_paid"),
        sa.UniqueConstraint("month", name="uq_pay_run_month"),
    )
    op.create_table(
        "pay_extras",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("run_id", "pay_runs"),
        _ref("staff_id", "staff"),
        sa.Column("label", sa.String(100), nullable=False),
        sa.Column("pay_amount", sa.Numeric(12, 2), nullable=False),
        _ref("created_by", "users", "SET NULL"),
        _now("created_at"),
        sa.CheckConstraint("pay_amount <> 0", name="ck_pay_extra_amount"),
    )
    op.create_index("ix_pay_extras_run", "pay_extras", ["run_id", "staff_id"])
    op.create_index("ix_pay_extras_staff", "pay_extras", ["staff_id"])
    op.create_table(
        "payslips",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("run_id", "pay_runs"),
        _ref("staff_id", "staff"),
        sa.Column("number", sa.String(32), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("job_title", sa.String(100)),
        sa.Column("department", sa.String(100)),
        sa.Column("pan_number", sa.String(20)),
        sa.Column("bank_name", sa.String(100)),
        sa.Column("bank_account", sa.String(40)),
        sa.Column("lines", JSONB, nullable=False),
        sa.Column("gross", sa.Numeric(12, 2), nullable=False),
        sa.Column("deductions", sa.Numeric(12, 2), nullable=False),
        sa.Column("net", sa.Numeric(12, 2), nullable=False),
        sa.CheckConstraint("net = gross - deductions AND net >= 0", name="ck_payslip_net"),
        sa.UniqueConstraint("run_id", "staff_id", name="uq_payslip"),
    )
    op.create_index("ix_payslips_staff", "payslips", ["staff_id"])

    # Teachers keep `teacher_id`; `staff_id` is for everybody else who works here.
    op.add_column("leave_requests", sa.Column("staff_id", sa.Integer, sa.ForeignKey("staff.id", ondelete="RESTRICT")))
    op.drop_constraint("ck_leave_one_person", "leave_requests", type_="check")
    op.create_check_constraint("ck_leave_one_person", "leave_requests", "num_nonnulls(student_id, teacher_id, staff_id) = 1")
    op.create_index("ix_leave_requests_staff", "leave_requests", ["staff_id", "start_date"])
    # Who already decides what admins may do gets it, and can pass it on.
    op.execute("""
        UPDATE admins SET permissions = array_append(permissions, 'manage_hr')
        WHERE 'manage_admins' = ANY(permissions) AND NOT 'manage_hr' = ANY(permissions)
    """)


def downgrade() -> None:
    op.execute("UPDATE admins SET permissions = array_remove(permissions, 'manage_hr')")
    op.execute("DELETE FROM leave_requests WHERE staff_id IS NOT NULL")
    op.drop_index("ix_leave_requests_staff", "leave_requests")
    op.drop_constraint("ck_leave_one_person", "leave_requests", type_="check")
    op.drop_column("leave_requests", "staff_id")
    op.create_check_constraint("ck_leave_one_person", "leave_requests", "num_nonnulls(student_id, teacher_id) = 1")
    for table in ("payslips", "pay_extras", "pay_runs", "staff_contracts", "staff"):
        op.drop_table(table)
