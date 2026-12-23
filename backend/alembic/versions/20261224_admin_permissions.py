"""Admin permissions are enforced from now on: existing admins get all of them.

Revision ID: w20261224_admin_permissions
Revises: v20261224_audit_log
Create Date: 2026-12-24
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY


revision = "w20261224_admin_permissions"
down_revision = "v20261224_audit_log"
branch_labels = None
depends_on = None

# Copied, not imported: a migration must keep doing what it did when it was written.
ALL = ("manage_students", "manage_teachers", "manage_academics", "manage_attendance",
       "manage_settings", "send_notifications", "view_audit_log", "manage_admins")


def upgrade() -> None:
    # Permissions live on the profile, so every admin login needs one.
    op.execute("""
        INSERT INTO admins (user_id, admin_id, name)
        SELECT u.id, 'ADM-U' || u.id, u.full_name FROM users u
        WHERE u.role = 'admin' AND NOT EXISTS (SELECT 1 FROM admins a WHERE a.user_id = u.id)
    """)
    # Nobody loses access; admins whose login was switched off start with none if they come back.
    # The old lists were never enforced and used other names.
    names = ", ".join(f"'{p}'" for p in ALL)
    op.execute(f"""
        UPDATE admins a SET permissions = CASE WHEN u.is_active THEN ARRAY[{names}] ELSE ARRAY[]::text[] END
        FROM users u WHERE u.id = a.user_id
    """)
    op.alter_column("admins", "permissions", existing_type=ARRAY(sa.Text), nullable=False,
                    server_default=sa.text("'{}'"))


def downgrade() -> None:
    op.alter_column("admins", "permissions", existing_type=ARRAY(sa.Text), nullable=True, server_default=None)
