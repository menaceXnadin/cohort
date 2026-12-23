"""Set-up commands (run from backend/)::

    python -m app.cli setup-db       # create the database if needed, build or upgrade the schema
    python -m app.cli create-admin   # add an administrator who can sign in

Both use ``DATABASE_URL_SYNC`` and are safe to repeat: ``setup-db`` never drops or empties anything.

The migration chain can't build an empty database (its oldest revisions assume existing tables), so
a new one starts from ``alembic/baseline/`` and is then upgraded like any other.
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

import psycopg2
from email_validator import EmailNotValidError, validate_email
from psycopg2 import sql
from sqlalchemy.engine import make_url

from app.core.config import settings
from app.core.permissions import ALL_PERMISSIONS
from app.core.security import get_password_hash

BACKEND_DIR = Path(__file__).resolve().parents[1]
BASELINE_DIR = BACKEND_DIR / "alembic" / "baseline"
BASELINE_REVISION = "n20251103_payload_receipts"  # the revision baseline/schema.sql corresponds to
MIN_PASSWORD_LENGTH = 8


def _connect(database: str | None = None):
    url = make_url(settings.database_url_sync)
    return psycopg2.connect(host=url.host or "localhost", port=url.port or 5432, user=url.username,
                            password=url.password, dbname=database or url.database, connect_timeout=10)


def _create_database_if_missing(name: str) -> bool:
    try:
        _connect().close()
        return False
    except psycopg2.OperationalError as exc:
        # The driver has no error code for a failed connection, so ask the server itself.
        try:
            conn = _connect("postgres")
        except psycopg2.OperationalError:
            raise SystemExit(f"Can't connect to PostgreSQL: {exc}") from None
    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,))
            if cur.fetchone():
                raise SystemExit(f"The database {name!r} exists, but connecting to it failed.")
            cur.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8'").format(sql.Identifier(name)))
            cur.execute(sql.SQL("ALTER DATABASE {} SET timezone TO {}").format(
                sql.Identifier(name), sql.Literal(settings.app_timezone)))
    finally:
        conn.close()
    return True


def _load_baseline_if_empty(name: str) -> bool:
    """Load the starting schema into an empty database, all or nothing."""
    conn = _connect()
    try:
        with conn, conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM pg_tables WHERE schemaname = 'public'")
            if cur.fetchone()[0]:
                cur.execute("SELECT to_regclass('public.alembic_version')")
                if cur.fetchone()[0] is None:
                    raise SystemExit(f"The database {name!r} has tables but no migration history. "
                                     "It doesn't look like a Cohort database, so nothing was changed.")
                return False
            for script in ("schema.sql", "reference_data.sql"):
                cur.execute((BASELINE_DIR / script).read_text(encoding="utf-8"))
            cur.execute("INSERT INTO public.alembic_version (version_num) VALUES (%s)", (BASELINE_REVISION,))
            return True
    finally:
        conn.close()


def setup_db() -> None:
    from alembic import command
    from alembic.config import Config

    name = make_url(settings.database_url_sync).database
    if _create_database_if_missing(name):
        print(f"Created database {name}")
    if _load_baseline_if_empty(name):
        print("Loaded the starting schema")
    cfg = Config()  # env.py takes the URL from the settings
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    command.upgrade(cfg, "head")
    print(f"{name} is up to date")


def create_admin(email: str, name: str, password: str) -> None:
    try:
        email = validate_email(email.strip(), check_deliverability=False).normalized
    except EmailNotValidError as exc:
        raise SystemExit(f"Not a valid email address: {exc}") from None
    name = name.strip()
    if not name:
        raise SystemExit("The name can't be empty.")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise SystemExit(f"The password needs at least {MIN_PASSWORD_LENGTH} characters.")
    conn = _connect()
    try:
        with conn, conn.cursor() as cur:
            cur.execute("SELECT 1 FROM users WHERE lower(email) = lower(%s)", (email,))
            if cur.fetchone():
                raise SystemExit(f"{email} already has an account.")
            cur.execute("INSERT INTO users (email, full_name, hashed_password, role, is_active) "
                        "VALUES (%s, %s, %s, 'admin', true) RETURNING id", (email, name, get_password_hash(password)))
            user_id = cur.fetchone()[0]
            cur.execute("INSERT INTO admins (user_id, admin_id, name, permissions) VALUES (%s, %s, %s, %s)",
                        (user_id, f"ADM{user_id:04d}", name, list(ALL_PERMISSIONS)))
            cur.execute("INSERT INTO audit_log (actor_name, action, entity_type, entity_id, summary) "
                        "VALUES ('Set-up command', 'created', 'user', %s, %s)",
                        (user_id, f"Added administrator {email}"))
    finally:
        conn.close()
    print(f"Created administrator {email}")


def _ask_password() -> str:
    # Not a command-line option: those end up in the shell history and the process list.
    from_env = os.environ.get("COHORT_ADMIN_PASSWORD")
    if from_env:
        return from_env
    password = getpass.getpass("Password: ")
    if getpass.getpass("Password again: ") != password:
        raise SystemExit("The passwords don't match.")
    return password


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="Cohort set-up commands")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup-db", help="create the database if needed and bring its schema up to date")
    admin = commands.add_parser("create-admin", help="add an administrator; asks for the password "
                                                     "(or reads COHORT_ADMIN_PASSWORD)")
    admin.add_argument("--email", required=True)
    admin.add_argument("--name", required=True)
    args = parser.parse_args(argv)
    if args.command == "setup-db":
        setup_db()
    else:
        create_admin(args.email, args.name, _ask_password())


if __name__ == "__main__":
    main(sys.argv[1:])
