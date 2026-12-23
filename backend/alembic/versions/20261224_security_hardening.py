"""Login sessions, login throttling, hashed reset tokens, class-targeted notifications, student notes.

Revision ID: u20261224_security_hardening
Revises: t20261223_low_turnout_review
Create Date: 2026-12-24
"""
import sqlalchemy as sa
from alembic import op


revision = "u20261224_security_hardening"
down_revision = "t20261223_low_turnout_review"
branch_labels = None
depends_on = None


def _ts(name: str, nullable: bool = False, default: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable,
                     server_default=sa.func.now() if default else None)


def upgrade() -> None:
    op.create_table(
        "user_sessions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        _ts("created_at", default=True),
        _ts("expires_at"),
        _ts("revoked_at", nullable=True),
    )
    op.create_index("ix_user_sessions_user", "user_sessions", ["user_id"])
    op.create_index("ix_user_sessions_expires", "user_sessions", ["expires_at"])

    op.create_table(
        "login_failures",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("ip_address", sa.String(45), nullable=False),
        _ts("created_at", default=True),
    )
    op.create_index("ix_login_failures_email", "login_failures", ["email", "created_at"])
    op.create_index("ix_login_failures_ip", "login_failures", ["ip_address", "created_at"])
    op.create_index("ix_login_failures_created", "login_failures", ["created_at"])

    op.create_table(
        "student_notes",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("student_id", sa.Integer, sa.ForeignKey("students.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("author_user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("author_name", sa.String(255), nullable=False),
        sa.Column("note", sa.Text, nullable=False),
        _ts("created_at", default=True),
    )
    op.create_index("ix_student_notes_student", "student_notes", ["student_id", "created_at"])

    # Reset tokens are stored as SHA-256 from now on. Outstanding plaintext ones (valid for an hour
    # at most) are retired, and no plaintext stays behind.
    op.execute("UPDATE password_reset_tokens SET is_used = TRUE, token = encode(sha256(convert_to(token, 'UTF8')), 'hex')")

    # NULL = every semester of the faculty. Class messages already carried the semester in payload.
    op.add_column("enhanced_notifications", sa.Column("target_semester", sa.Integer, nullable=True))
    op.execute("""
        UPDATE enhanced_notifications SET target_semester = (payload->>'semester')::int
        WHERE scope = 'faculty_specific' AND payload->>'semester' ~ '^[0-9]{1,2}$'
          AND (payload ? 'sent_by_teacher' OR payload ? 'class_cancelled' OR payload ? 'class_restored')
    """)


def downgrade() -> None:
    op.drop_column("enhanced_notifications", "target_semester")
    op.drop_table("student_notes")
    op.drop_table("login_failures")
    op.drop_table("user_sessions")
