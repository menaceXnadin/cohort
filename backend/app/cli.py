"""Set-up commands (run from backend/)::

    python -m app.cli setup-db       # create the database if needed, build or upgrade the schema
    python -m app.cli create-admin   # add an administrator who can sign in
    python -m app.cli backup         # back up the database and uploaded files, delete old backups
    python -m app.cli test-backup    # restore the newest backup into a temporary database
    python -m app.cli run-backups    # keep running: back up every night, test-backup every week
    python -m app.cli restore        # restore a backup into a new database, and its files into UPLOAD_DIR

All use ``DATABASE_URL_SYNC``. None of them changes an existing database, except that ``setup-db``
applies new migrations.

The migration chain can't build an empty database (its oldest revisions assume existing tables), so
a new one starts from ``alembic/baseline/`` and is then upgraded like any other.
"""
from __future__ import annotations

import argparse
import getpass
import logging
import os
import sys
import time
from pathlib import Path

import psycopg2
from email_validator import EmailNotValidError, validate_email
from psycopg2 import sql
from sqlalchemy.engine import make_url

from app.core.config import settings
from app.core.permissions import ALL_PERMISSIONS
from app.core.security import get_password_hash
from app.services import backup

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


def _report(restored: backup.Restored) -> str:
    counts = restored.counts
    return (f"{len(counts)} tables, {counts['users']} users, {counts.get('attendance_records', 0)} attendance records, "
            f"{restored.files} uploaded files")


def _warn_about(missing: list[str]) -> None:
    if missing:
        print(f"WARNING: {len(missing)} uploaded files are missing or damaged:", *missing[:10], sep="\n  ", file=sys.stderr)


def _backup_command(args) -> None:
    try:
        if args.command == "backup":
            made = backup.create(backup.folder(args.dir), keep=args.keep)
            print(f"Backed up to {made.path} ({made.path.stat().st_size / 1_048_576:.1f} MB) with {made.files} "
                  f"uploaded files; deleted {len(made.deleted)} old")
            _warn_about(made.missing)
        elif args.command == "run-backups":
            logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
            while True:
                backup.run_due(backup.folder(args.dir), keep=settings.backup_keep)
                time.sleep(600)
        elif args.command == "test-backup":
            directory = backup.folder(args.dir)
            path = Path(args.file) if args.file else next(reversed(backup.list_backups(directory)), None)
            if path is None:
                raise backup.BackupError(f"There are no backups in {directory}.")
            tested = backup.test(path)
            print(f"{path} can be restored: {_report(tested)}")
            _warn_about(tested.missing)
        else:
            restored = backup.restore(Path(args.file), args.into)
            print(f"Restored into {args.into}: {_report(restored)}")
            _warn_about(restored.missing)
            print("To use it, point DATABASE_URL and DATABASE_URL_SYNC to it, run setup-db and restart the backend.")
    except (backup.BackupError, psycopg2.Error, OSError) as exc:
        raise SystemExit(f"Failed: {exc}") from None


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="Cohort set-up commands")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup-db", help="create the database if needed and bring its schema up to date")
    admin = commands.add_parser("create-admin", help="add an administrator; asks for the password "
                                                     "(or reads COHORT_ADMIN_PASSWORD)")
    admin.add_argument("--email", required=True)
    admin.add_argument("--name", required=True)
    make = commands.add_parser("backup", help="back up the database and uploaded files, and delete old backups")
    make.add_argument("--dir", help="folder for the backups (default: BACKUP_DIR)")
    make.add_argument("--keep", type=int, default=settings.backup_keep, help="how many to keep (default: BACKUP_KEEP)")
    nightly = commands.add_parser("run-backups", help="keep running: back up every night and test a restore every week")
    nightly.add_argument("--dir", help="folder for the backups (default: BACKUP_DIR)")
    check = commands.add_parser("test-backup", help="restore a backup into a temporary database, then drop that")
    check.add_argument("--dir", help="folder to take the newest backup from (default: BACKUP_DIR)")
    check.add_argument("--file", help="test this file instead")
    back = commands.add_parser("restore", help="restore a backup into a new database, and its files into UPLOAD_DIR")
    back.add_argument("--file", required=True)
    back.add_argument("--into", required=True, help="name of the database to create; it must not exist")
    args = parser.parse_args(argv)
    if args.command == "setup-db":
        setup_db()
    elif args.command in ("backup", "run-backups", "test-backup", "restore"):
        _backup_command(args)
    else:
        create_admin(args.email, args.name, _ask_password())


if __name__ == "__main__":
    main(sys.argv[1:])
