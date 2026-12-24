"""How many students can check in with their face at once? Run it on the server's hardware.

Usage (from backend/)::

    venv/Scripts/python.exe -m scripts.loadtest.face_checkins [--students 60]

A whole class sends its check-in at the same moment to a real server process with the real face
engine, on a throwaway database (``attendancedb_load_gw9``, dropped afterwards), and asks for its
place in the line every two seconds, as the check-in page does. Meanwhile somebody else opens a page once a second. Everyone uses the same sample face, so this measures speed only.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path

DB_NAME = "attendancedb_load_gw9"
PORT = 8019
FRAMES = 6  # what the check-in page sends: 2 straight, 4 turned


def sample_burst(service) -> tuple[list[str], list[float]]:
    """Six camera-sized frames of InsightFace's sample photo (the head turned left in four), and
    the face's embedding."""
    import cv2
    import insightface
    import numpy as np

    photo = cv2.imread(str(Path(insightface.__file__).parent / "data" / "images" / "t1.jpg"))
    best = None
    for face in service.detect_faces(photo):
        if best is None or abs(face["yaw"]) < abs(best["yaw"]):
            best = face
    x1, y1, x2, y2 = best["bbox"]
    half = (y2 - y1) * 0.8
    cx, cy = best["kps"][2]  # the nose is the centre, so squeezing one side looks like a turn
    xs, ys = np.meshgrid(np.linspace(-1, 1, 640), np.linspace(-1, 1, 480))

    def frame(squeeze: float) -> np.ndarray:
        x = np.where(xs < 0, xs, xs * squeeze) * half * 4 / 3 + cx
        return cv2.remap(photo, x.astype(np.float32), (ys * half + cy).astype(np.float32), cv2.INTER_LINEAR,
                         borderMode=cv2.BORDER_REPLICATE)

    straight, turned = frame(1.0), None
    for squeeze in (1.6, 2.0, 0.6, 0.5):
        turned = frame(squeeze)
        if service.analyze_image(turned, with_liveness=False)["face"]["yaw"] >= 0.2:
            break
    else:
        raise SystemExit("Could not make a turned frame from the sample photo.")
    frames = [straight] * 2 + [turned] * (FRAMES - 2)
    encoded = [base64.b64encode(cv2.imencode(".jpg", f, [cv2.IMWRITE_JPEG_QUALITY, 85])[1]).decode() for f in frames]
    return encoded, service.analyze_image(straight, with_liveness=False)["face"]["embedding"]


def seed(conn, students: int, embedding: list[float]) -> tuple[int, list[int], int]:
    """One class that is open for check-in now. Returns the session, the user ids and an admin's."""
    import json

    from app.core.clock import app_now
    from app.core.permissions import ALL_PERMISSIONS

    now = app_now()
    emb = json.dumps(embedding)
    policy = json.dumps({"require_presence_code": False, "antispoof_threshold": 0.0, "min_sharpness": 0.0,
                         "frontal_max_yaw": 0.15})
    with conn, conn.cursor() as cur:
        def one(sql, *args):
            cur.execute(sql, args)
            return cur.fetchone()[0]

        cur.execute("DELETE FROM system_settings WHERE key = 'face_verification'")
        cur.execute("INSERT INTO system_settings (key, value, category, data_type, is_active) "
                    "VALUES ('face_verification', %s, 'attendance', 'json', true)", (policy,))
        term = one("INSERT INTO semester_configurations (semester_name, semester_number, academic_year, start_date, end_date, "
                   "is_current, is_active) VALUES ('Load', 1, %s, %s::date - 30, %s::date + 60, true, true) "
                   "RETURNING id", now.year, now.date(), now.date())
        faculty = one("INSERT INTO faculties (name, code) VALUES ('Load', 'LOAD') RETURNING id")
        subject = one("INSERT INTO subjects (name, code, faculty_id) VALUES ('Load', 'LOAD1', %s) RETURNING id", faculty)
        session = one("INSERT INTO class_sessions (subject_id, faculty_id, semester, term_id, session_date, start_time, end_time, "
                      "status) VALUES (%s, %s, 1, %s, %s, %s, '23:59', 'scheduled') RETURNING id",
                      subject, faculty, term, now.date(), now.time().replace(microsecond=0))
        admin = one("INSERT INTO users (email, full_name, hashed_password, role, is_active) "
                    "VALUES ('admin@load.test', 'Admin', 'x', 'admin', true) RETURNING id")
        cur.execute("INSERT INTO admins (user_id, admin_id, name, permissions) VALUES (%s, 'L1', 'Admin', %s)",
                    (admin, list(ALL_PERMISSIONS)))
        cur.execute("INSERT INTO users (email, full_name, hashed_password, role, is_active) SELECT 's' || i || '@load.test', "
                    "'Student ' || i, 'x', 'student', true FROM generate_series(1, %s) i RETURNING id", (students,))
        users = [r[0] for r in cur.fetchall()]
        cur.execute("INSERT INTO students (user_id, student_id, name, faculty, faculty_id, semester, year, batch, enrolled_on, "
                    "face_encoding, face_enrollment_status, face_model) SELECT id, 'L' || id, full_name, 'Load', %s, 1, 1, 2026, "
                    "%s::date - 30, %s, 'enrolled', 'insightface/buffalo_l' FROM users WHERE role = 'student'",
                    (faculty, now.date(), emb))
        cur.execute("INSERT INTO face_templates (student_id, model, pose, embedding) SELECT id, face_model, 'front', "
                    "face_encoding FROM students")
        cur.execute("INSERT INTO face_challenges (id, student_id, purpose, action, created_at, expires_at) SELECT 'load' || user_id, "
                    "id, 'checkin', 'turn_left', now(), now() + interval '1 hour' FROM students")
    return session, users, admin


async def measure(session: int, users: list[int], admin: int, frames: list[str]) -> None:
    import httpx

    from app.core.security import create_access_token

    def headers(user: int, role: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {create_access_token({'sub': str(user), 'role': role})}"}

    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{PORT}", timeout=600, limits=httpx.Limits(max_connections=None)) as http:
        for _ in range(240):
            try:
                await http.get("/health")
                break
            except httpx.TransportError:
                await asyncio.sleep(0.5)
        pages, outcomes, done = [], [], asyncio.Event()
        places: dict[int, list[tuple[float, int]]] = {}  # user -> (when, seconds left it was told)
        guesses: list[float] = []  # told minus real, seconds

        async def open_page() -> None:
            started = time.perf_counter()
            res = await http.get("/api/faculties/", headers=headers(admin, "admin"))
            pages.append((time.perf_counter() - started, res.status_code))

        async def visitor() -> None:
            opened = []
            while not done.is_set():
                opened.append(asyncio.create_task(open_page()))
                await asyncio.sleep(1)
            await asyncio.gather(*opened)

        async def ask_for_place(user: int) -> None:
            while True:
                res = await http.get("/api/face-recognition/checkin-progress", headers=headers(user, "student"))
                left = res.json().get("estimated_seconds")
                if left is not None:
                    places.setdefault(user, []).append((time.perf_counter(), left))
                await asyncio.sleep(2)

        async def check_in(user: int) -> None:
            started = time.perf_counter()
            asking = asyncio.create_task(ask_for_place(user))
            res = await http.post("/api/face-recognition/mark-attendance", headers=headers(user, "student"),
                                  json={"frames": frames, "session_id": session, "challenge_id": f"load{user}"})
            body = res.json()
            code = "ok" if body.get("success") else f"{res.status_code} {body.get('code') or body.get('detail')}"
            finished = time.perf_counter()
            outcomes.append((finished - started, code))
            asking.cancel()
            guesses.extend(at + left - finished for at, left in places.pop(user, []))

        await open_page()
        pages.clear()
        started = time.perf_counter()
        other = asyncio.create_task(visitor())
        await asyncio.gather(*(check_in(u) for u in users))
        took = time.perf_counter() - started
        done.set()
        await other
    codes = {c: sum(1 for _, x in outcomes if x == c) for _, c in outcomes}
    waits = sorted(t for t, _ in outcomes)
    print(f"{len(users)} students at once: {codes}")
    print(f"  all done after {took:.0f} s = {len(users) / took:.1f} check-ins per second")
    print(f"  a student waited {statistics.median(waits):.0f} s (median), {waits[-1]:.0f} s at most")
    if guesses:
        print(f"  the waiting time shown was off by {statistics.median(abs(g) for g in guesses):.0f} s (median), "
              f"{max(abs(g) for g in guesses):.0f} s at most")
    print(f"  other pages took {statistics.median(t for t, _ in pages) * 1000:.0f} ms (median), "
          f"{max(t for t, _ in pages) * 1000:.0f} ms at most; failed: {sum(1 for _, s in pages if s != 200)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--students", type=int, default=60)
    args = parser.parse_args()

    os.environ["ATTENDAI_TEST_DB_NAME"] = DB_NAME
    from tests.support.testenv import configure_environment

    cfg = configure_environment()  # before anything imports app
    from tests.support.database import _connect_test_db, build_test_database, drop_database

    from app.services.insightface_service import insightface_service

    frames, embedding = sample_burst(insightface_service)
    build_test_database(cfg.name, cfg.sync_url_str)
    server = None
    try:
        conn = _connect_test_db(cfg.name)
        session, users, admin = seed(conn, args.students, embedding)
        conn.close()
        server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(PORT), "--log-level", "error",
                                   "--no-access-log"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        asyncio.run(measure(session, users, admin, frames))
    finally:
        if server:
            server.terminate()
            server.wait()
        drop_database(cfg.name)


if __name__ == "__main__":
    main()
