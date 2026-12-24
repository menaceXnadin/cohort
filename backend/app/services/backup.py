"""Database backups with pg_dump (``python -m app.cli backup``, ``test-backup`` and ``restore``).

A backup holds everything in the database, including face data and password hashes: keep the files
as safe as the database. A restore always goes into a new database, never over an existing one.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import psycopg2
from psycopg2 import sql
from sqlalchemy.engine import make_url

from app.core.clock import get_app_tz, utc_now
from app.core.config import settings

BACKEND_DIR = Path(__file__).resolve().parents[2]
STATUS_FILE = "status.json"  # written by run_due, read by the health check
TEST_EVERY = timedelta(days=7)

logger = logging.getLogger(__name__)


class BackupError(Exception):
    pass


def _url():
    return make_url(settings.database_url_sync)


def folder(chosen: Optional[str] = None) -> Path:
    path = Path(chosen or settings.backup_dir)
    return path if path.is_absolute() or chosen else BACKEND_DIR / path


def _tool(name: str) -> str:
    if settings.pg_bin_dir:
        found = shutil.which(name, path=settings.pg_bin_dir)
    else:
        found = shutil.which(name)
        if not found and os.name == "nt":  # the Windows installer doesn't add PostgreSQL to PATH
            base = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "PostgreSQL"
            versions = sorted((p for p in base.glob("*/bin") if p.parent.name.isdigit()), key=lambda p: int(p.parent.name))
            found = next((f for p in reversed(versions) if (f := shutil.which(name, path=str(p)))), None)
    if not found:
        raise BackupError(f"{name} was not found. Install the PostgreSQL client tools or set PG_BIN_DIR.")
    return found


def _run(tool: str, *args: str, connect: bool = True) -> str:
    url, env = _url(), dict(os.environ)
    server = []
    if connect:
        server = ["--host", url.host or "localhost", "--port", str(url.port or 5432), "--username", url.username or "", "--no-password"]
        if url.password:
            env["PGPASSWORD"] = url.password  # an argument would show in the process list
    done = subprocess.run([_tool(tool), *server, *args], env=env, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", stdin=subprocess.DEVNULL)
    if done.returncode:
        raise BackupError(f"{tool} failed: {done.stderr.strip()[-2000:]}")
    return done.stdout


def list_backups(directory: Path, database: Optional[str] = None) -> list[Path]:
    """Backups this module made of ``database``, oldest first. Other files are never touched."""
    pattern = re.compile(re.escape(database or _url().database) + r"-\d{8}-\d{6}\.dump")
    return sorted((p for p in directory.glob("*.dump") if pattern.fullmatch(p.name)), key=lambda p: p.name)


def create(directory: Path, *, keep: int, now: Optional[datetime] = None) -> tuple[Path, list[Path]]:
    """Make a backup, then delete all but the newest ``keep``. Returns the file and the deleted ones."""
    if keep < 1:
        raise BackupError("At least one backup must be kept.")
    directory.mkdir(parents=True, exist_ok=True)
    database = _url().database
    for left_over in directory.glob(f"{database}-*.partial"):  # from a backup that was killed
        if left_over.stat().st_mtime < (utc_now() - timedelta(days=1)).timestamp():
            left_over.unlink()
    target = directory / f"{database}-{now or utc_now():%Y%m%d-%H%M%S}.dump"
    if target.exists():
        raise BackupError(f"{target} already exists.")
    partial = target.with_suffix(".partial")
    try:
        os.close(os.open(partial, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600))
        _run("pg_dump", "--format=custom", "--no-owner", "--no-privileges", "--file", str(partial), database)
        _contents(partial)
        partial.replace(target)  # a file with the final name is always complete
    finally:
        partial.unlink(missing_ok=True)
    old = list_backups(directory)[:-keep]
    for path in old:
        path.unlink()
    return target, old


def _contents(path: Path) -> None:
    if "TABLE DATA public alembic_version" not in _run("pg_restore", "--list", str(path), connect=False):
        raise BackupError(f"{path} is not a backup of a Cohort database.")


def _connect(database: str):
    url = _url()
    return psycopg2.connect(host=url.host or "localhost", port=url.port or 5432, user=url.username, password=url.password,
                            dbname=database, connect_timeout=10)


def _admin(statement) -> None:
    conn = _connect("postgres")
    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            cur.execute(statement)
    finally:
        conn.close()


def _drop(database: str) -> None:
    _admin(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(database)))


def restore(path: Path, into: str) -> dict[str, int]:
    """Restore ``path`` into the new database ``into`` and return the row count of each table."""
    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", into):
        raise BackupError("The database name can have small letters, digits and _.")
    if not path.is_file():
        raise BackupError(f"{path} doesn't exist.")
    _contents(path)
    try:
        _admin(sql.SQL("CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8'").format(sql.Identifier(into)))
    except psycopg2.errors.DuplicateDatabase:
        raise BackupError(f"The database {into} already exists. Nothing was changed; choose another name.") from None
    try:
        _admin(sql.SQL("ALTER DATABASE {} SET timezone TO {}").format(sql.Identifier(into), sql.Literal(settings.app_timezone)))
        _run("pg_restore", "--exit-on-error", "--no-owner", "--no-privileges", "--dbname", into, str(path))
        conn = _connect(into)
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename")
                counts = {}
                for (table,) in cur.fetchall():
                    cur.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table)))
                    counts[table] = cur.fetchone()[0]
        finally:
            conn.close()
        if not counts.get("alembic_version"):  # a new server has no users yet
            raise BackupError("The restored database is empty.")
        return counts
    except BaseException:
        _drop(into)  # made a moment ago by this function
        raise


def test(path: Path) -> dict[str, int]:
    """Prove that ``path`` can be restored, in a temporary database that is dropped afterwards."""
    name = f"{_url().database.lower()[:35]}_restore_{utc_now():%Y%m%d%H%M%S}"
    counts = restore(path, name)
    _drop(name)
    return counts


def newest_at(directory: Path) -> Optional[datetime]:
    backups = list_backups(directory)
    return datetime.strptime(backups[-1].stem[-15:], "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc) if backups else None


def _status(directory: Path) -> dict:
    try:
        return json.loads((directory / STATUS_FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def run_due(directory: Path, *, keep: int, now: Optional[datetime] = None) -> bool:
    """Make tonight's backup if there is none yet and, once a week, prove that it can be restored.

    Failures are logged and kept for the health check; a failed backup is due again next time.
    """
    now = now or utc_now()
    local = now.astimezone(get_app_tz())
    slot = local.replace(hour=settings.backup_hour, minute=0, second=0, microsecond=0)
    if slot > local:
        slot -= timedelta(days=1)
    newest = newest_at(directory)
    if newest and newest >= slot:
        return False
    directory.mkdir(parents=True, exist_ok=True)
    status = {**_status(directory), "problem": None}
    step = "backup"
    try:
        made, _ = create(directory, keep=keep, now=now)
        logger.info("Backed up to %s", made)
        tested = status.get("tested_at")
        if not tested or now - datetime.fromisoformat(tested) >= TEST_EVERY - timedelta(hours=12):
            step = "restore test"
            test(made)
            status["tested_at"] = now.isoformat()
            logger.info("%s can be restored", made)
    except (BackupError, psycopg2.Error, OSError) as exc:
        logger.error("The %s failed: %s", step, exc)
        status["problem"] = step
    partial = directory / f"{STATUS_FILE}.new"
    partial.write_text(json.dumps(status), encoding="utf-8")
    partial.replace(directory / STATUS_FILE)
    return True


def health(directory: Path, max_age: timedelta) -> str:
    """``ok``, ``late`` (no recent backup) or ``failed`` (the last backup or restore test)."""
    if _status(directory).get("problem"):
        return "failed"
    newest = newest_at(directory)
    return "ok" if newest and utc_now() - newest <= max_age else "late"
