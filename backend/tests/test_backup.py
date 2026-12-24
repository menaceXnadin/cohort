"""``python -m app.cli backup | test-backup | restore``: a backup is only one if it can be restored."""
from __future__ import annotations

import re
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from app.services import backup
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
    [path] = tmp_path.iterdir()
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
    done, broken = [], set()

    def step(name, result):
        def run(directory_or_path, **kwargs):
            done.append(name)
            if name in broken:
                raise backup.BackupError("disk full")
            if name == "backup":
                path = tmp_path / f"{backup._url().database}-{kwargs['now']:%Y%m%d-%H%M%S}.dump"
                path.write_text("x")
                return path, []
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
    monkeypatch.setattr(backup, "utc_now", lambda: start + timedelta(days=10))
    assert backup.health(tmp_path, timedelta(hours=30)) == "late"


def test_only_old_backups_of_this_database_are_deleted(tmp_path, monkeypatch):
    database_name = backup._url().database
    keep_me = [tmp_path / n for n in (f"{database_name}_old-20200101-000000.dump", "notes.dump", f"{database_name}.dump")]
    old = [tmp_path / f"{database_name}-2026010{d}-000000.dump" for d in (1, 2, 3)]
    for path in keep_me + old:
        path.write_text("x")
    monkeypatch.setattr(backup, "_run", lambda tool, *a, **k: "TABLE DATA public alembic_version")
    made, deleted = backup.create(tmp_path, keep=2, now=datetime(2026, 1, 4))
    assert deleted == old[:2]
    assert set(tmp_path.iterdir()) == {*keep_me, old[2], made}

    def fail(*a, **k):
        raise backup.BackupError("disk full")

    monkeypatch.setattr(backup, "_run", fail)  # a failed backup deletes nothing
    with pytest.raises(backup.BackupError):
        backup.create(tmp_path, keep=1, now=datetime(2026, 1, 5))
    assert set(tmp_path.iterdir()) == {*keep_me, old[2], made}
