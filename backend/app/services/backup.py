"""Backups of the database (pg_dump) and the uploaded files (``python -m app.cli backup``,
``test-backup`` and ``restore``).

A backup holds everything in the database, including face data and password hashes: keep the files
as safe as the database. A restore always goes into a new database, never over an existing one.

Uploaded files never change, so each is copied once, into ``<database>-files/`` next to the dumps.
``<dump>.files`` lists those a dump needs; a copy is deleted when no kept backup lists it.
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
from typing import Iterator, NamedTuple, Optional

import psycopg2
from psycopg2 import sql
from sqlalchemy.engine import make_url

from app.core.clock import get_app_tz, utc_now
from app.core.config import settings

BACKEND_DIR = Path(__file__).resolve().parents[2]
STATUS_FILE = "status.json"  # written by run_due, read by the health check
TEST_EVERY = timedelta(days=7)
#: Tables with uploaded files (``stored_name``, ``size_bytes``) and their folder in UPLOAD_DIR.
FILE_TABLES = {"course_materials": "materials", "assignments": "assignments",
               "assignment_submission_files": "assignments", "application_files": "applications"}

logger = logging.getLogger(__name__)


class BackupError(Exception):
    pass


class Made(NamedTuple):
    path: Path
    deleted: list[Path]
    files: int
    missing: list[str]  # files the database refers to that are neither in UPLOAD_DIR nor in the backup


class Restored(NamedTuple):
    counts: dict[str, int]  # rows of each table
    files: int
    missing: list[str]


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


# ---------------------------------------------------------------------------- uploaded files


def _store(dump: Path) -> Path:
    return dump.parent / f"{dump.stem[:-16]}-files"  # the name without -YYYYMMDD-HHMMSS


def _file_list(dump: Path) -> Path:
    return dump.with_suffix(".files")


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except FileNotFoundError:
        return -1


def _walk(root: Path) -> Iterator[str]:
    for parent, _, names in os.walk(root):
        for name in names:
            yield (Path(parent) / name).relative_to(root).as_posix()


def _copy(source: Path, target: Path) -> None:
    """Copy so that a file with the final name is always complete."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(f"{target.name}.partial")
    try:
        shutil.copyfile(source, partial)
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)


def _copy_new_files(store: Path) -> set[str]:
    """Copy the uploaded files that aren't in the store yet. Returns all uploaded files."""
    uploads, seen = Path(settings.upload_dir), set()
    for name in _walk(uploads):
        # Larger: it was still being uploaded last time. A smaller one is damaged, so the copy stays.
        if (uploads / name).is_file() and _size(uploads / name) > _size(store / name):
            try:
                _copy(uploads / name, store / name)
            except FileNotFoundError:  # deleted a moment ago
                continue
        seen.add(name)
    return seen


def _files_in(database: str) -> dict[str, int]:
    """The files the database refers to, with their sizes."""
    files = {}
    conn = _connect(database)
    try:
        with conn.cursor() as cur:
            for table, subfolder in FILE_TABLES.items():
                cur.execute("SELECT to_regclass(%s)", (f"public.{table}",))
                if cur.fetchone()[0] is None:  # a database from before this table
                    continue
                cur.execute(sql.SQL("SELECT stored_name, size_bytes FROM public.{} WHERE stored_name IS NOT NULL")
                            .format(sql.Identifier(table)))
                files.update({f"{subfolder}/{name[:2]}/{name}": size for name, size in cur})  # as class_content._path
    finally:
        conn.close()
    return files


def _delete_unlisted(store: Path, dumps: list[Path]) -> None:
    """Delete the copies that no backup lists, except new ones: another backup may be running."""
    listed: set[str] = set()
    for dump in dumps:
        if _file_list(dump).exists():  # not made for backups from before uploaded files were included
            listed.update(_file_list(dump).read_text(encoding="utf-8").splitlines())
    yesterday = (utc_now() - timedelta(days=1)).timestamp()
    for name in list(_walk(store)):
        if name not in listed and (store / name).stat().st_mtime < yesterday:
            (store / name).unlink()


def _put_back(store: Path, wanted: dict[str, int]) -> list[str]:
    """Copy the ``wanted`` files that UPLOAD_DIR lacks back into it; never replaces one. Returns the missing ones."""
    uploads, missing = Path(settings.upload_dir), []
    for name, size in wanted.items():
        target = uploads / name
        if target.exists():
            if _size(target) != size:
                missing.append(name)
        elif _size(store / name) == size:
            _copy(store / name, target)
            if os.name != "nt" and os.geteuid() == 0:  # the backend, which isn't root, must be able to change it
                owner = uploads.stat()
                for path in (target, target.parent, target.parent.parent):
                    os.chown(path, owner.st_uid, owner.st_gid)
        else:
            missing.append(name)
    return missing


# ---------------------------------------------------------------------------- backups


def create(directory: Path, *, keep: int, now: Optional[datetime] = None) -> Made:
    """Back up the database and the uploaded files, then delete all but the newest ``keep`` backups."""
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
    partial, store = target.with_suffix(".partial"), _store(target)
    store.mkdir(mode=0o700, exist_ok=True)
    try:
        files = _copy_new_files(store)  # before the dump: a file may be deleted while it runs
        os.close(os.open(partial, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600))
        _run("pg_dump", "--format=custom", "--no-owner", "--no-privileges", "--file", str(partial), database)
        _contents(partial)
        wanted = _files_in(database)
        files |= _copy_new_files(store)  # and again: files may have been added while it ran
        missing = sorted(name for name, size in wanted.items() if _size(store / name) != size)
        files |= wanted.keys() - set(missing)  # keeps the copies of files that UPLOAD_DIR has lost
        _file_list(target).write_text("".join(f"{name}\n" for name in sorted(files)), encoding="utf-8")
        partial.replace(target)  # a file with the final name is always complete
    finally:
        partial.unlink(missing_ok=True)
    backups = list_backups(directory)
    old, kept = backups[:-keep], backups[-keep:]
    for path in old:
        path.unlink()
        _file_list(path).unlink(missing_ok=True)
    _delete_unlisted(store, kept)
    return Made(target, old, len(files), missing)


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


def restore(path: Path, into: str, *, put_back: bool = True) -> Restored:
    """Restore ``path`` into the new database ``into``, and the files it refers to into UPLOAD_DIR.

    Without ``put_back`` the files are only looked for in the backup.
    """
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
        wanted, store = _files_in(into), _store(path)
        missing = _put_back(store, wanted) if put_back else [n for n, size in wanted.items() if _size(store / n) != size]
        return Restored(counts, len(wanted) - len(missing), sorted(missing))
    except BaseException:
        _drop(into)  # made a moment ago by this function
        raise


def test(path: Path) -> Restored:
    """Prove that ``path`` can be restored, in a temporary database that is dropped afterwards."""
    name = f"{_url().database.lower()[:35]}_restore_{utc_now():%Y%m%d%H%M%S}"
    restored = restore(path, name, put_back=False)
    _drop(name)
    return restored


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
        made = create(directory, keep=keep, now=now)
        logger.info("Backed up to %s with %d uploaded files", made.path, made.files)
        missing = made.missing
        tested = status.get("tested_at")
        if not tested or now - datetime.fromisoformat(tested) >= TEST_EVERY - timedelta(hours=12):
            step = "restore test"
            missing = test(made.path).missing
            status["tested_at"] = now.isoformat()
            logger.info("%s can be restored", made.path)
        if missing:
            logger.error("%d uploaded files are missing or damaged, such as %s", len(missing), missing[0])
            status["problem"] = "files"
    except (BackupError, psycopg2.Error, OSError) as exc:
        logger.error("The %s failed: %s", step, exc)
        status["problem"] = step
    partial = directory / f"{STATUS_FILE}.new"
    partial.write_text(json.dumps(status), encoding="utf-8")
    partial.replace(directory / STATUS_FILE)
    return True


def health(directory: Path, max_age: timedelta) -> str:
    """``ok``, ``late`` (no recent backup), ``failed`` (the last backup or restore test) or
    ``files_missing`` (it worked, but the database refers to uploaded files that are gone)."""
    problem = _status(directory).get("problem")
    if problem and problem != "files":
        return "failed"
    newest = newest_at(directory)
    if not newest or utc_now() - newest > max_age:
        return "late"
    return "files_missing" if problem else "ok"
