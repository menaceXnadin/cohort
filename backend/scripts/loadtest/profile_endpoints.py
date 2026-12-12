"""Profile every GET endpoint against ``attendancedb_load`` as admin, teacher and student.

Usage (from backend/, after build_load_db)::

    venv/Scripts/python.exe -m scripts.loadtest.profile_endpoints [--out results.json] [--only substring]

Runs the real FastAPI app in-process over httpx's ASGI transport (no scheduler, InsightFace
stubbed), against the load database behind the harness name guard. For each route and role it
reports the HTTP status, the best of ``--repeat`` wall times, the number of SQL statements and
the time spent in SQL, so N+1 patterns and slow queries stand out.
"""
from __future__ import annotations

import argparse
import asyncio
import contextvars
import json
import os
import re
import time

LOAD_DB_NAME = "attendancedb_load"

_stats: contextvars.ContextVar[dict | None] = contextvars.ContextVar("sql_stats", default=None)


def _install_sql_counter(engine) -> None:
    from sqlalchemy import event

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def _before(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        conn.info.setdefault("_t0", []).append(time.perf_counter())

    @event.listens_for(engine.sync_engine, "after_cursor_execute")
    def _after(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        t0 = conn.info["_t0"].pop()
        s = _stats.get()
        if s is not None:
            dt = time.perf_counter() - t0
            s["n"] += 1
            s["sql_s"] += dt
            if dt > s["slowest_s"]:
                s["slowest_s"], s["slowest_sql"] = dt, " ".join(statement.split())[:300]


async def _ids(db) -> dict:
    from sqlalchemy import text

    q = lambda sql: db.execute(text(sql))  # noqa: E731
    admin = (await q("SELECT u.id, a.id FROM users u JOIN admins a ON a.user_id = u.id LIMIT 1")).first()
    teacher = (await q("""SELECT u.id, t.id FROM teachers t JOIN users u ON u.id = t.user_id
                          WHERE EXISTS (SELECT 1 FROM class_schedules cs WHERE cs.teacher_id = t.id)
                          ORDER BY t.id LIMIT 1""")).first()
    subj = (await q(f"SELECT subject_id, faculty_id, semester FROM class_schedules WHERE teacher_id = {teacher[1]} "
                    "ORDER BY id LIMIT 1")).first()
    student = (await q(f"SELECT u.id, s.id FROM students s JOIN users u ON u.id = s.user_id "
                       f"WHERE s.faculty_id = {subj[1]} AND s.semester = {subj[2]} ORDER BY s.id LIMIT 1")).first()
    session = (await q(f"SELECT id FROM class_sessions WHERE subject_id = {subj[0]} AND status = 'held' "
                       "ORDER BY session_date DESC, start_time DESC LIMIT 1")).scalar()
    record = (await q(f"SELECT id FROM attendance_records WHERE session_id = {session} LIMIT 1")).scalar()
    event_id = (await q("SELECT id FROM academic_events LIMIT 1")).scalar()
    term = (await q("SELECT id FROM semester_configurations LIMIT 1")).scalar()
    threshold = (await q("SELECT id FROM attendance_thresholds LIMIT 1")).scalar()
    await db.commit()
    return {
        "admin_user": admin[0], "admin_id": admin[1], "teacher_user": teacher[0], "teacher_id": teacher[1],
        "student_user": student[0], "student_id": student[1], "subject_id": subj[0], "faculty_id": subj[1],
        "semester": subj[2], "session_id": session, "record_id": record, "attendance_id": record,
        "event_id": event_id, "config_id": term, "threshold_id": threshold, "class_id": subj[0],
        "key": "attendance_policy",
    }


async def main_async(args) -> None:
    import httpx

    from app.core.clock import app_now
    from app.core.database import AsyncSessionLocal, async_engine
    from app.core.security import create_access_token
    from app.main import app
    from fastapi.routing import APIRoute

    _install_sql_counter(async_engine)
    async with AsyncSessionLocal() as db:
        ids = await _ids(db)
    now = app_now()
    ids.update(year=now.year, month=now.month)
    tokens = {
        "admin": create_access_token({"sub": str(ids["admin_user"]), "role": "admin"}),
        "teacher": create_access_token({"sub": str(ids["teacher_user"]), "role": "faculty"}),
        "student": create_access_token({"sub": str(ids["student_user"]), "role": "student"}),
    }
    print("ids:", ids, flush=True)

    routes = sorted({r.path for r in app.routes if isinstance(r, APIRoute) and "GET" in r.methods})
    skip = re.compile(r"(/stream|/export|/download|/pdf|/csv|/docs|/openapi|/redoc|/face/.*image)")
    results = []
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://load", timeout=None) as http:
        for path in routes:
            if skip.search(path) or (args.only and args.only not in path):
                continue
            params = re.findall(r"\{(\w+)(?::\w+)?\}", path)
            if any(p not in ids for p in params):
                results.append({"path": path, "skipped": f"unknown params {params}"})
                continue
            url = re.sub(r"\{(\w+)(?::\w+)?\}", lambda m: str(ids[m.group(1)]), path)
            # Common query params for scoped reads
            sep = "&" if "?" in url else "?"
            url_q = f"{url}{sep}subject_id={ids['subject_id']}&faculty_id={ids['faculty_id']}&semester={ids['semester']}"
            for role, tok in tokens.items():
                best = None
                for _ in range(args.repeat):
                    stats = {"n": 0, "sql_s": 0.0, "slowest_s": 0.0, "slowest_sql": ""}
                    token = _stats.set(stats)
                    t0 = time.perf_counter()
                    try:
                        resp = await asyncio.wait_for(http.get(url_q, headers={"Authorization": f"Bearer {tok}"}),
                                                      timeout=args.timeout)
                        status = resp.status_code
                    except asyncio.TimeoutError:
                        status = "timeout"
                    except Exception as exc:  # noqa: BLE001 - record and continue
                        status = f"error: {type(exc).__name__}: {str(exc)[:120]}"
                    wall = time.perf_counter() - t0
                    _stats.reset(token)
                    row = {"path": path, "role": role, "status": status, "ms": round(wall * 1000, 1),
                           "sql": stats["n"], "sql_ms": round(stats["sql_s"] * 1000, 1),
                           "slowest_sql_ms": round(stats["slowest_s"] * 1000, 1), "slowest_sql": stats["slowest_sql"]}
                    if best is None or row["ms"] < best["ms"]:
                        best = row
                    if status == "timeout" or status in (401, 403, 404, 405, 422):
                        break
                results.append(best)
                if best["status"] == 200 and (best["ms"] > args.flag_ms or best["sql"] > args.flag_sql):
                    print(f"SLOW {best['ms']:>9.1f} ms {best['sql']:>6} sql  {role:7s} {path}", flush=True)

    ok = [r for r in results if r.get("status") == 200]
    ok.sort(key=lambda r: r["ms"], reverse=True)
    print(f"\n{len(ok)} successful calls; top 40 by wall time:")
    print(f"{'ms':>9} {'sql':>6} {'sql_ms':>9} {'slow_q':>8}  role     path")
    for r in ok[:40]:
        print(f"{r['ms']:>9.1f} {r['sql']:>6} {r['sql_ms']:>9.1f} {r['slowest_sql_ms']:>8.1f}  {r['role']:7s}  {r['path']}")
    errors = [r for r in results if r.get("status") not in (200, 401, 403, 404, 405, 422) and "skipped" not in r]
    if errors:
        print(f"\n{len(errors)} errors/timeouts:")
        for r in errors:
            print(f"  {r['status']}  {r['role']}  {r['path']}")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(results, fh, indent=1, default=str)
        print(f"\nfull results: {args.out}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out")
    ap.add_argument("--only")
    ap.add_argument("--repeat", type=int, default=2)
    ap.add_argument("--timeout", type=float, default=120.0)
    ap.add_argument("--flag-ms", type=float, default=300.0)
    ap.add_argument("--flag-sql", type=int, default=50)
    args = ap.parse_args()

    os.environ["ATTENDAI_TEST_DB_NAME"] = LOAD_DB_NAME
    from tests.support.testenv import configure_environment

    configure_environment()
    from tests.support import fake_face
    from tests.support.database import install_connection_guard

    fake_face.install()
    install_connection_guard()
    asyncio.run(main_async(args))


if __name__ == "__main__":
    main()
