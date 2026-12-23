"""``python -m app.cli``: a fresh install must end with a current schema and a working admin."""
from __future__ import annotations

import os
import subprocess
import sys

import psycopg2
import pytest

from app.core.security import verify_password
from tests.support import database, testenv

PASSWORD = "first-admin-pass"


@pytest.fixture
def fresh_db(test_db):
    """Name and environment of a guarded database that doesn't exist yet."""
    name = testenv.assert_safe_db_name(test_db.name.replace("attendancedb_test", "attendancedb_migtest"))
    database.drop_database(name)
    url = testenv.server_url().set(drivername="postgresql", database=name)
    env = {**os.environ, "DATABASE_URL_SYNC": url.render_as_string(hide_password=False),
           "COHORT_ADMIN_PASSWORD": PASSWORD, "PYTHONIOENCODING": "utf-8"}
    yield name, env
    database.drop_database(name)


def cli(env, *args):
    return subprocess.run([sys.executable, "-m", "app.cli", *args], cwd=testenv.BACKEND_DIR, env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=120)


def query(name, statement):
    conn = psycopg2.connect(testenv.server_url().set(database=name).render_as_string(hide_password=False))
    try:
        with conn.cursor() as cur:
            cur.execute(statement)
            return cur.fetchall()
    finally:
        conn.close()


def test_fresh_install_then_repeat(fresh_db, test_db):
    name, env = fresh_db
    first = cli(env, "setup-db")
    assert first.returncode == 0, first.stderr
    assert query(name, "SELECT version_num FROM alembic_version") == [(schema_head(test_db),)]
    assert query(name, "SELECT count(*) FROM attendance_thresholds") == [(4,)]

    added = cli(env, "create-admin", "--email", "First@example.com", "--name", "First Admin")
    assert added.returncode == 0, added.stderr
    assert PASSWORD not in added.stdout + added.stderr
    [(role, active, hashed, profile)] = query(
        name, "SELECT u.role::text, u.is_active, u.hashed_password, a.name FROM users u JOIN admins a ON a.user_id = u.id")
    assert (role, active, profile) == ("admin", True, "First Admin")
    assert verify_password(PASSWORD, hashed)

    # Running everything again changes nothing.
    assert cli(env, "setup-db").returncode == 0
    again = cli(env, "create-admin", "--email", "first@example.com", "--name", "Someone Else")
    assert again.returncode != 0 and "already has an account" in again.stderr
    assert query(name, "SELECT count(*) FROM users") == [(1,)]


def test_refuses_a_foreign_database(fresh_db):
    name, env = fresh_db
    database.recreate_database(name)
    conn = psycopg2.connect(testenv.server_url().set(database=name).render_as_string(hide_password=False))
    with conn, conn.cursor() as cur:
        cur.execute("CREATE TABLE something_else (id int)")
    conn.close()
    result = cli(env, "setup-db")
    assert result.returncode != 0 and "nothing was changed" in result.stderr
    assert query(name, "SELECT tablename FROM pg_tables WHERE schemaname = 'public'") == [("something_else",)]


def schema_head(test_db):
    return query(test_db.name, "SELECT version_num FROM alembic_version")[0][0]
