"""``python -m app.cli backup | test-backup | restore``: a backup is only one if it can be restored."""
from __future__ import annotations

import asyncio
import io
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from app.core.config import settings
from app.services import backup, class_content
from tests.support import database, testenv
from tests.test_setup_cli import cli, fresh_db, query  # noqa: F401


@pytest.fixture
def cohort(fresh_db):  # noqa: F811
    """A database with one administrator, and a pg_dump that can read it."""
    name, env = fresh_db
    try:
        client = int(re.search(r"\) (\d+)", subprocess.run([backup._tool("pg_dump"), "--version"], capture_output=True, text=True).stdout)[1])
    except backup.BackupError as exc:
        pytest.skip(str(exc))
    assert cli(env, "setup-db").returncode == 0
    if client < int(query(name, "SHOW server_version_num")[0][0]) // 10000:
        pytest.skip("pg_dump is older than the server")
    assert cli(env, "create-admin", "--email", "a@example.com", "--name", "Áshā").returncode == 0
    return name, env


def databases(name):
    """The test database and everything made from it."""
    return {r[0] for r in query("postgres", f"SELECT datname FROM pg_database WHERE starts_with(datname, '{name}')")}


def test_backup_test_and_restore(cohort, tmp_path):
    name, env = cohort
    made = cli(env, "backup", "--dir", str(tmp_path))
    assert made.returncode == 0, made.stderr
    [path] = tmp_path.glob("*.dump")
    before = databases(name)
    tested = cli(env, "test-backup", "--dir", str(tmp_path))
    assert "can be restored" in tested.stdout and "1 users" in tested.stdout, tested.stderr
    assert databases(name) == before  # the temporary database is gone

    refused = cli(env, "restore", "--file", str(path), "--into", name)
    assert refused.returncode != 0 and "already exists" in refused.stderr
    copy = f"{name}_copy"
    try:
        assert cli(env, "restore", "--file", str(path), "--into", copy).returncode == 0
        for statement in ("SELECT version_num FROM alembic_version", "SELECT email, full_name FROM users", "SHOW timezone"):
            assert query(copy, statement) == query(name, statement)
    finally:
        assert copy.startswith("attendancedb_migtest")
        drop(copy)


def drop(name):
    conn = database.psycopg2.connect(testenv.server_url().set(database="postgres").render_as_string(hide_password=False))
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    conn.close()


def test_a_broken_file_is_refused_and_leaves_nothing(cohort, tmp_path):
    name, env = cohort
    bad = tmp_path / f"{name}-20260101-000000.dump"
    bad.write_bytes(b"not a backup")
    before = databases(name)
    assert cli(env, "test-backup", "--file", str(bad)).returncode != 0
    assert databases(name) == before


def test_nightly_backups_and_weekly_restore_tests(tmp_path, monkeypatch):
    done, broken, missing = [], set(), []

    def step(name, result):
        def run(directory_or_path, **kwargs):
            done.append(name)
            if name in broken:
                raise backup.BackupError("disk full")
            if name == "backup":
                path = tmp_path / f"{backup._url().database}-{kwargs['now']:%Y%m%d-%H%M%S}.dump"
                path.write_text("x")
                return backup.Made(path, [], 0, list(missing))
            return backup.Restored({}, 0, list(missing))
        return run

    monkeypatch.setattr(backup, "create", step("backup", None))
    monkeypatch.setattr(backup, "test", step("restore test", None))
    start = datetime(2026, 9, 1, 20, 0, tzinfo=timezone.utc)  # 01:45 in Kathmandu, before tonight's backup

    def at(**later):
        done.clear()
        backup.run_due(tmp_path, keep=3, now=start + timedelta(**later))
        monkeypatch.setattr(backup, "utc_now", lambda: start + timedelta(**later))
        return done, backup.health(tmp_path, timedelta(hours=30))

    assert at() == (["backup", "restore test"], "ok")  # a new server doesn't wait for the night
    assert at(minutes=10) == ([], "ok")
    assert at(minutes=20) == (["backup"], "ok")  # 02:05
    assert at(hours=23) == ([], "ok")
    broken.add("backup")
    assert at(days=1, minutes=20) == (["backup"], "failed")
    assert at(days=1, minutes=30) == (["backup"], "failed")  # tried again soon
    broken.clear()
    assert at(days=1, minutes=40) == (["backup"], "ok")
    broken.add("restore test")
    assert at(days=7, minutes=20) == (["backup", "restore test"], "failed")
    broken.clear()
    assert at(days=8, minutes=20) == (["backup", "restore test"], "ok")
    missing.append("materials/ab/abc")
    assert at(days=9, minutes=20) == (["backup"], "files_missing")
    assert at(days=9, minutes=30) == ([], "files_missing")  # the backup itself was made
    missing.clear()
    assert at(days=9, hours=24, minutes=20) == (["backup"], "ok")
    monkeypatch.setattr(backup, "utc_now", lambda: start + timedelta(days=12))
    assert backup.health(tmp_path, timedelta(hours=30)) == "late"


def test_only_old_backups_of_this_database_are_deleted(tmp_path, monkeypatch):
    database_name = backup._url().database
    keep_me = [tmp_path / n for n in (f"{database_name}_old-20200101-000000.dump", "notes.dump", f"{database_name}.dump")]
    old = [tmp_path / f"{database_name}-2026010{d}-000000.dump" for d in (1, 2, 3)]
    for path in keep_me + old:
        path.write_text("x")
    monkeypatch.setattr(backup, "_run", lambda tool, *a, **k: "TABLE DATA public alembic_version")
    monkeypatch.setattr(backup, "_files_in", lambda database: {})
    made = backup.create(tmp_path, keep=2, now=datetime(2026, 1, 4))
    assert made.deleted == old[:2]
    left = {*keep_me, old[2], made.path, made.path.with_suffix(".files"), tmp_path / f"{database_name}-files"}
    assert set(tmp_path.iterdir()) == left

    def fail(*a, **k):
        raise backup.BackupError("disk full")

    monkeypatch.setattr(backup, "_run", fail)  # a failed backup deletes nothing
    with pytest.raises(backup.BackupError):
        backup.create(tmp_path, keep=1, now=datetime(2026, 1, 5))
    assert set(tmp_path.iterdir()) == left


# ---------------------------------------------------------------------------- uploaded files


def test_every_table_with_uploaded_files_is_backed_up():
    from app.models import Base

    assert {t.name for t in Base.metadata.tables.values() if "stored_name" in t.c} == set(backup.FILE_TABLES)


def execute(name, statement, *values):
    conn = database.psycopg2.connect(testenv.server_url().set(database=name).render_as_string(hide_password=False))
    with conn, conn.cursor() as cur:
        cur.execute(statement, values)
    conn.close()


def test_uploaded_files_come_back_with_the_database(cohort, tmp_path, monkeypatch):
    name, env = cohort
    uploads, backups, moved = tmp_path / "uploads", tmp_path / "backups", tmp_path / "new-server"
    env = {**env, "UPLOAD_DIR": str(uploads)}
    monkeypatch.setattr(settings, "upload_dir", str(uploads))
    stored = asyncio.run(class_content.store_file("applications", "letter.pdf", io.BytesIO(b"%PDF letter"), 11))
    execute(name, """
        WITH f AS (INSERT INTO faculties (name) VALUES ('Backup faculty') RETURNING id),
             r AS (INSERT INTO admission_rounds (name, opens_on, closes_on, starts_on)
                   VALUES ('2026', '2026-01-01', '2026-02-01', '2026-03-01') RETURNING id),
             a AS (INSERT INTO applications (round_id, faculty_id, reference, full_name, email, phone_number, date_of_birth, address,
                                             guardian_name, guardian_phone, school, qualification, grade, completed_year, photo)
                   SELECT r.id, f.id, 'R1', 'Applicant', 'b@example.com', '1', '2005-01-01', 'x', 'x', '1', 'x', 'x', 'A', 2025, ''
                   FROM r, f RETURNING id)
        INSERT INTO application_files (application_id, file_name, stored_name, size_bytes) SELECT id, %s, %s, %s FROM a
        """, *stored.values())
    made = cli(env, "backup", "--dir", str(backups))
    assert "1 uploaded files" in made.stdout and "WARNING" not in made.stderr, made.stderr
    tested = cli(env, "test-backup", "--dir", str(backups))
    assert "1 uploaded files" in tested.stdout and "WARNING" not in tested.stderr, tested.stderr

    [path], copy = backups.glob("*.dump"), f"{name}_copy"
    env["UPLOAD_DIR"] = str(moved)
    for lost in (False, True):
        if lost:
            for file in [*moved.rglob("*"), *(backups / f"{name}-files").rglob("*")]:
                if file.is_file():
                    file.unlink()
        try:
            back = cli(env, "restore", "--file", str(path), "--into", copy)
            assert back.returncode == 0, back.stderr
            assert ("WARNING: 1 uploaded files" in back.stderr) is lost
            if not lost:
                monkeypatch.setattr(settings, "upload_dir", str(moved))
                assert asyncio.run(class_content.stored_file("applications", stored["stored_name"])).read_bytes() == b"%PDF letter"
        finally:
            drop(copy)


def test_file_copies_live_as_long_as_a_backup_needs_them(tmp_path, monkeypatch):
    uploads, backups = tmp_path / "uploads", tmp_path / "backups"
    store = backups / f"{backup._url().database}-files"
    monkeypatch.setattr(settings, "upload_dir", str(uploads))
    monkeypatch.setattr(backup, "_run", lambda tool, *a, **k: "TABLE DATA public alembic_version")
    wanted = {}
    monkeypatch.setattr(backup, "_files_in", lambda database: dict(wanted))

    def night(day):
        for file in store.rglob("*"):
            os.utime(file, (0, 0))  # copied long ago
        made = backup.create(backups, keep=2, now=datetime(2026, 1, day))
        return made.missing, {f.name: f.read_text() for f in store.rglob("*") if f.is_file()}

    def put(name, text):
        path = uploads / "materials" / name[:2] / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    first = put("aa1", "half")
    assert night(1) == ([], {"aa1": "half"})
    first.write_text("whole file")  # it was still being uploaded
    second = put("bb1", "second")
    wanted.update({"materials/aa/aa1": 10, "materials/bb/bb1": 6})
    both = {"aa1": "whole file", "bb1": "second"}
    assert night(2) == ([], both)

    first.write_text("")  # damaged, and the other is lost: the copies are kept however many nights pass
    second.unlink()
    for day in (3, 4, 5):
        assert night(day) == ([], both)
    wanted.pop("materials/bb/bb1")  # deleted in Cohort
    assert night(6) == ([], both)  # the backup of day 5 still needs it
    assert night(7) == ([], {"aa1": "whole file"})
    wanted["materials/cc/cc1"] = 3
    assert night(8) == (["materials/cc/cc1"], {"aa1": "whole file"})


def test_putting_files_back_never_replaces_one(tmp_path, monkeypatch):
    store, uploads = tmp_path / "store", tmp_path / "uploads"
    monkeypatch.setattr(settings, "upload_dir", str(uploads))
    for root, text in ((store, "old"), (uploads, "changed")):
        (root / "materials").mkdir(parents=True)
        (root / "materials" / "a").write_text(text)
    assert backup._put_back(store, {"materials/a": 3}) == ["materials/a"]
    assert (uploads / "materials" / "a").read_text() == "changed"
