# Testing

## Backend (pytest)
Run the suite from `backend/`:

```
cd backend
venv/Scripts/python.exe -m pytest -q        # ~70 s, 695 tests at last count
```

- **Config:** `backend/pytest.ini` sets `testpaths=tests`, `asyncio_mode=auto` and session-scoped event loops. A repo-root `conftest.py` stops pytest from collecting the legacy scripts in `tests/backend/**`, some of which call `localhost:8000` when imported.
- **Test database:** every session builds a throwaway `attendancedb_test` on the local PostgreSQL server:
  1. drop and create it;
  2. load `backend/alembic/baseline/schema.sql` (a schema-only dump of the pre-redesign database) and `reference_data.sql`;
  3. `alembic stamp n20251103_payload_receipts`;
  4. `alembic upgrade head`, so every run also exercises the latest migration.

  The database is dropped afterwards unless you pass `--keep-test-db`. A name guard allows only `attendancedb_test`, `attendancedb_migtest` and `attendancedb_load`, each optionally with a `_gw<N>` suffix, and a connection guard refuses any other database.
- **Parallel runs:** when several agents or terminals run tests at once, give each its own database, e.g. `ATTENDAI_TEST_DB_NAME=attendancedb_test_gw42 venv/Scripts/python.exe -m pytest -q`. Otherwise one run drops the database under another. `ATTENDAI_TEST_PG_URL` overrides the server.
- **Isolation:** each test runs in an outer transaction and the routes' commits release savepoints (`join_transaction_mode="create_savepoint"`); everything is rolled back afterwards. An error response rolls back the shared session and expires ORM objects, so capture ids before making a call that may fail. Tests that hit sync `get_sync_db` routes need `@pytest.mark.committing`; the database is then truncated and re-seeded.
- **App import:** InsightFace is stubbed in `sys.modules` before the app is imported, every Settings env var is set explicitly (nothing falls back to `backend/.env`), and the scheduler never starts. httpx's `ASGITransport` doesn't run the app's lifespan.

### Fixtures (`backend/tests/conftest.py`, `tests/support/*`)
- `db`: an `AsyncSession` inside the per-test transaction.
- `client`: an httpx `AsyncClient` against the app, with `get_db` overridden.
- `factory`: raw-SQL factories for `faculty`, `subject`, `user`, `admin`, `teacher`, `student`, `class_schedule`, `term`, `academic_event`/`holiday`/`exam`/`cancelled_class`, `attendance_record`, and `cohort` (faculty + subject + teacher + students + weekly schedule + term). All accept `**extra` columns.
- `auth_headers(entity)` and `token_for(entity, **claims)`: real JWTs without a session (`sid`). Sign in through `/auth/login` to test session behaviour.
- `frozen_now(dt)`: freezes `app.core.clock`; always use it for time-dependent tests.
- `fake_face`: the stubbed face engine (`tests/support/fake_face.py`). It implements the engine API of [face-verification.md §3](face-verification.md): `set_face(...)`, `set_frames([...])` with `frontal(emb)`, `turned(emb, 'left'|'right')`, `face_spec(...)`; ready-made `checkin_burst(emb, direction)` and `enrolment_burst(emb)`; `blend(a, b, w)` for borderline similarities; `liveness_available = False` to simulate missing anti-spoof models. `RELAXED_FACE_POLICY` turns off head turn, liveness and presence code.
- `face_policy(**values)`: writes (merges) the `face_verification` setting and commits; use it to switch face checks on or off per test.
- `tests/domain/conftest.py`: a shared cohort fixture for domain tests. It pins `tracking_start_date` to 2025-12-01, because the migration writes the real migration date.

### Layout
| File | Covers |
|---|---|
| `tests/domain/test_pure_rules.py` | Check-in window boundaries, reason/`confirm_held` matrix, exact-fraction eligibility, bands, streaks, day classification |
| `tests/domain/test_terms.py`, `test_instructional_calendar.py` | Term resolution and validation, weekly off-day, holidays, exams, the academic-year label |
| `tests/domain/test_class_sessions.py` | Materialization idempotency, tracking start, make-ups, event reconcile/restore |
| `tests/domain/test_recording.py` | Writer permissions, overrides, audit, all-or-nothing batches, cancelled sessions |
| `tests/domain/test_finalizer.py` | Held-only absences, idempotency, enrollment, low-turnout review, lock contention, job_runs |
| `tests/domain/test_metrics.py`, `test_edge_cases.py`, `test_clock.py` | Metrics definitions and the regressions found in review |
| `tests/test_routes_*.py` | HTTP integration per route group (attendance, teacher, student/face, terms/calendar) |
| `tests/test_routes_auth.py` | Sign-in sessions, logout, refresh, login throttle, change and reset password |
| `tests/domain/test_cohort_history.py` | A student who changes class keeps counting in the old one up to that day: class lists, finalizer, unrecorded list, metrics |
| `tests/test_timetable_terms.py` | One timetable per term: sessions, defaults, copying and clashes, refusals, teacher access, the reminder before a term ends or starts |
| `tests/test_results.py` | Grade and GPA arithmetic, grading rules, marks entry, submit/publish/send back, who may do what, fixed grades after rule changes, change log, delete guards |
| `tests/test_retakes.py` | Retakes, CGPA, term GPA with retakes, the list of subjects to pass, refusals, cancelling, not on the attendance register, transcript |
| `tests/test_materials.py` | Course materials: who may add, change and open them, file and link checks, coming and past terms, retakes, deleting files, change log |
| `tests/test_fees.py` | Fees: many classes at once, charging and newcomers, taking charges back, discounts, overdue, credit, receipt numbers, sending a payment twice, cancelling, daily totals, who may see it |
| `tests/test_assignments.py` | Assignments: who may set, change and open them, due times, handing in and replacing work, late work, marking and taking marks back, files, notifications, retakes, change log, delete guards |
| `tests/test_exams.py` | Exam times, rooms, seats (kept, shared, too few), invigilators, who may sit, publishing and notifications, what students, teachers and invigilators see |
| `tests/test_leave.py` | Asking, deciding, withdrawing and cancelling leave; what it does to existing records, registers and the finalizer; who may see it |
| `tests/test_promotion.py` | Promoting a faculty: moves, graduates, repeaters, undo, warnings, refusals, permissions, faculty length |
| `tests/test_applicant_guardian_emails.py` | Emails to applicants (reference, last decision only) and the guardians' evening summary: what is in it, once a day, nothing twice, switched off |
| `tests/test_email.py` | Email off by default, reset by email, retries, who gets a notification, ordering, purge (fake mail server) |
| `tests/test_permissions.py` | Every admin write names a permission (allowlist with reasons), view-only admins, reset links, managing admins |
| `tests/test_audit_log.py` | Change log: actor, old and new values, deletes, rollbacks, no secrets, filters and paging |
| `tests/test_routes_access.py` | Who can read what: student and teacher scoping, notes, settings, analytics, notification targeting |
| `tests/test_face_gallery.py` | 1:N face search follows registrations and deletions; no database connection is held while the engine works |
| `tests/test_report_cache.py` | School-wide reports at a large school: kept, refreshed, prepared in advance; live at a small one |
| `tests/test_student_list.py` | Student list: search, filters, order, pages, counts, who sees whom, removing and restoring |
| `tests/test_checkin_live.py` | The line for the face engine (order, estimate, `checkin-progress`) and the class count (`checkin-count`) |
| `tests/test_face_checkin.py`, `test_face_presence.py` | Face check-in: every §7 code path, the student face test (§7.2), lock-out, attempts log, challenges, presence-code and attempts endpoints |
| `tests/test_face_enrollment.py` | Enrolment, deletion, admin reset, duplicate and spoof blocking, student payload privacy |
| `tests/domain/test_face_math.py`, `test_presence_code.py`, `test_face_policy.py`, `test_campus_network.py` | Pure face helpers, rotating codes, policy parsing and validation, campus addresses |
| `tests/test_metrics_consumers.py` | Every percentage endpoint reports the same numbers |
| `tests/test_account_setup.py` | Students, teachers and admins added one by one: the link to choose a password, on screen and by email |
| `tests/test_guardians.py` | Guardians: every endpoint they can reach (walks all routes), only their own students, the same numbers as the student, one account for several students, removing the last one, password links |
| `tests/test_admissions.py` | Admissions: from application to signed-in student, what is refused, open days, limits per address, withdrawing, seats, rounds, permission, no promotion before classes start |
| `tests/test_library.py` | Library: catalogue and copy numbers, lending and returning, fines on the fee account, waiving, limits, renewing, lost and withdrawn copies, reminders sent once, who sees what |
| `tests/test_hostel.py` | Hostels: rooms, giving places, moving and correcting, moving out, monthly fees charged once, taken back and charged again, who may see what |
| `tests/test_hr.py` | Staff records with and without accounts, contracts, paid and unpaid leave, a month of salaries from draft to paid, private values in the change log, who may see what |
| `tests/test_id_cards.py` | The university's words and logo, photos of staff, who gets an ID card and what is on it |
| `tests/test_route_guards.py` | Fails if any write endpoint lacks auth (allowlist: login, forgot/reset password, applying) |
| `tests/test_student_photos.py` | The office's photo: compulsory for a new student, what is refused, who may see it, adding by student ID, and face registration by another person |
| `tests/test_teacher_list.py` | The Teachers page's list: pages, search, faculty, admins only; removing, restoring and deleting for good |
| `tests/test_teacher_import.py` | Importing teachers: problems by line, all or nothing, set-up links, more than 999 IDs in a year |
| `tests/test_student_import.py` | Importing students: problems by line, all or nothing, repeating a file, set-up links, a full file of 5,000 |
| `tests/test_health.py` | `GET /api/health`: database, scheduler and backup problems give 503 without details |
| `tests/test_backup.py` | Nightly and weekly runs, backup, restore into a new database, restore test, which old files are deleted, and uploaded files: copied once, kept while a backup needs them, put back by a restore. Skipped without a `pg_dump` as new as the server |
| `tests/test_setup_cli.py` | `app.cli`: a fresh install gets the current schema and a working admin (uses its own `attendancedb_migtest*` database) |
| `tests/test_harness_smoke.py` | Harness safety: DB guard, no `.env` leaks, scheduler off, rollback |

Rules for tests:
- Encode the rules in [domain-rules.md](domain-rules.md). Never change an expected outcome just to make the code pass.
- If the code contradicts a rule, mark the test `xfail(strict=True, reason="SPEC VIOLATION: …")` and fix the code.

If the schema baseline must change (rare), regenerate it with `backend/tests/schema/regenerate_baseline.py`. It reads from the live DB, read-only.

## CI
`.github/workflows/ci.yml` runs on pull requests and pushes to `master`: the backend suite against PostgreSQL 17 (`ATTENDAI_TEST_PG_URL`; the face engine is stubbed, so no models are downloaded), the frontend type check, lint and build, and the server images (built, then `setup-db` run in them).

## Frontend
There are no frontend unit tests. Checks:

```
cd frontend
npx tsc -p tsconfig.app.json --noEmit   # must report 0 errors
npm run lint                            # 0 errors expected (warnings are fast-refresh/hook-deps)
npm run build
```

### Visual QA in a browser
Run both dev servers (backend :8000, frontend :8080) and check pages in a real browser: the chrome-devtools MCP tools, or headless Chrome driven over CDP. Check light and dark mode (localStorage `attendai-theme` = `light` / `dark`, then reload) and phone, tablet and desktop widths (390, 1024, 1440).

Local logins on the dummy `attendancedb` (passwords are not stored in this public repo; ask the project owner):

| Role | Email |
|---|---|
| Admin | `admin@attendance.com` |
| Teacher | `teacher.test@university.edu` (teaches Programming Fundamentals 1 and Operating Systems 1, Computer Science semester 1) |
| Student | `aarati.shrestha@students.example.edu` (and the other `*@students.example.edu` QA students) |

These exist only in the local dummy database. When you capture screenshots for the landing page (`src/assets/landing/screens/`), rewrite any real-looking personal emails or phone numbers in the page before capturing.

## Legacy scripts
`tests/backend/**` (repo root) holds old ad-hoc scripts: analysis, data population and migrations that run against a live DB. They are not a test suite, are git-ignored, and describe pre-redesign behaviour.

## Load testing (`backend/scripts/loadtest/`)
Not part of pytest; run them by hand to measure the schema and endpoints at university scale.
- `face_checkins.py` measures a whole class checking in at once: the real engine, a real server process on port 8019 and a throwaway database `attendancedb_load_gw9`. Run it on the hardware you plan to use (`--students 60`); it takes about a minute.
- `build_load_db.py` builds `attendancedb_load` through the test harness (baseline + migrations) and fills it with about 50,000 students, 600 teachers, 960 subjects, 3,840 weekly slots and one term of class sessions and attendance (~16M records near the end of the term, 4 GB; takes about 7 minutes). Logins use the password `LoadTest123!` (`admin@load.test`, `t<n>@load.test`, `s<n>@load.test`). Run from `backend/`: `venv/Scripts/python.exe -m scripts.loadtest.build_load_db`.
- `profile_endpoints.py` calls every GET route in-process as admin, teacher and student against that database and reports the time and SQL statement count per request (`--out`, `--only`, `--repeat`, `--flag-ms`, `--flag-sql`).
- Drop the database when you're done: `DROP DATABASE attendancedb_load`.
- Scale regressions are also covered in pytest: `tests/domain/test_large_id_lists.py` (metrics batches with 40,000 ids, school-wide shortcuts equal the scoped forms), `tests/test_routes_scale.py` (pagination, row-count estimates, cascade-preview counts) and `tests/test_routes_serialization_regressions.py` (null `marked_by`, event dates, notification 403s).

