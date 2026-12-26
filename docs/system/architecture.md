# System architecture

Cohort is a face-recognition attendance system for a university. It started as a final-year project and is not deployed. The local database holds dummy data only.

## Components

```
Browser (React SPA, Vite dev server :8080)
  │  /api/* → proxied to the backend; JWT in an Authorization header
  ▼
FastAPI backend (uvicorn :8000)  ──►  PostgreSQL 17 "attendancedb" (TZ Asia/Kathmandu)
  │  routes → domain services → SQLAlchemy async models
  ├─ face engine (insightface_service): InsightFace buffalo_l detection + recognition,
  │   MiniFASNet anti-spoofing (ONNX, CPU), run in worker threads
  └─ in-process scheduler: session materialization + auto-absent finalizer every 10 min
```

- **Frontend:** `frontend/`, built with React 18, TypeScript, Vite, Tailwind, shadcn/Radix and TanStack Query. The UI follows Microsoft Teams / Fluent 2 styling. MediaPipe detects and captures faces in the browser, and the backend does the matching. Details are in [frontend.md](frontend.md).
- **Backend:** `backend/app/`, running FastAPI with SQLAlchemy 2 async (asyncpg), Alembic, InsightFace + onnxruntime and bcrypt/JWT. Python 3.13 in `backend/venv`; `backend/requirements.txt` pins the versions installed there (only the packages the code imports). The face engine is described in [face-verification.md](face-verification.md) §2–§3; `backend/scripts/calibrate_face_threshold.py` calibrates the match threshold from labelled photos; `backend/scripts/loadtest/` builds and profiles a 50,000-student database (see [testing.md](testing.md)).
- **Database:** see [database.md](database.md). All endpoints are listed in [api-reference.md](api-reference.md).

## Backend layout (`backend/app`)

| Path | Role |
|---|---|
| `main.py` | App factory, CORS, router mounting (all under `/api`), and `lifespan` (starts and stops the scheduler) |
| `core/config.py` | `Settings` (pydantic-settings, reads `backend/.env`) |
| `core/database.py` | Async engine, `AsyncSessionLocal`, `get_db` dependency, `Base` |
| `core/security.py` | bcrypt hashing; `create_access_token` (HS256, `sub` = user id, `role`) |
| `core/clock.py` | **The only clock**: `app_now()`, `app_today()`, `combine_local`, `local_naive`, `set_now_provider` |
| `core/permissions.py` | The admin permissions and what each one allows |
| `core/sql_utils.py` | `in_ids(col, ids)`: `col = ANY(:ids)` with one array parameter. Use it for any id list that grows with students, sessions or records: asyncpg caps a statement at 32,767 parameters, so an expanding `IN` crashes at university scale |
| `api/dependencies.py` | Auth: `get_signed_in_user` (HTTPBearer → JWT → user, and checks that the role matches the DB), `get_current_user` (the same without guardians), `get_current_guardian`, `get_current_student`/`get_current_teacher`/`get_current_admin`, `require_admin_role`, `require_permission(...)`, `require_staff(...)`, `require_roles(...)`, `require_teacher_or_admin`, `require_debug_admin`, `has_role`/`role_of`, `resolve_student_scope`, `get_teacher_cohorts` |
| `api/routes/*.py` | One router per area (attendance, teacher_dashboard, schedules, face_recognition, student_attendance, analytics, admin_semester_config, system_settings, auto_absent_trigger, …) |
| `api/calendar.py` | Calendar event CRUD (`/api/calendar/*`), which reconciles sessions when events change |
| `models/` | `__init__.py` (users, students, teachers, admins, faculties, subjects, attendance_records, marks, notifications, …), `attendance_sessions.py` (ClassSession, AttendanceAuditLog, JobRun + StrEnum constants), `calendar.py` (academic events, semester_configurations, …), `schedule.py` (class_schedules), `system_settings.py`, `notifications.py`, `results.py` (result sheets), `exams.py` (exams, rooms, seats), `leave.py` (leave requests) |
| `services/` | Domain services (next section), plus `insightface_service.py`, `email_service.py`, `scheduler_service.py`, and older services kept as thin wrappers (`accurate_attendance_calculator.py`, `academic_calculator.py`, `session_metrics_service.py`, `streak_badge_system.py`, `automatic_semester.py`, `calendar_generator.py` (disabled)). `timetable.py` copies a term's timetable |

### Domain services (the attendance core)
The rules live in [domain-rules.md](domain-rules.md).

| Service | Responsibility |
|---|---|
| `attendance_policy.py` | Loads `AttendancePolicy` from `system_settings` and thresholds. Pure helpers: `percentage`, `eligible`, `band_for` |
| `term_service.py` | Current and reporting term from `semester_configurations` (by date), term validation, `get_term_context` |
| `instructional_calendar.py` | Expected sessions for a date (term window, weekly off-day, holidays, exams), `day_status`, weekday↔enum mapper |
| `class_sessions.py` | Creating sessions (`ensure_sessions_for`, `materialize_sessions`), cancel/uncancel/make-up/clear-review, unrecorded queries, reconciling sessions with calendar events, roster rules |
| `attendance_recording.py` | **The single writer**: `record_attendance` (teacher/admin, register submissions), `student_self_checkin`, `find_checkin_session`, `set_metrics_exclusion`, `apply_leave` (excuses absences, or takes that back); permission, window, reason and `confirm_held` rules; audit rows |
| `attendance_metrics.py` | **The single percentage implementation**: `compute_student_metrics`, batch helpers, cohort/subject metrics, day statuses, streaks |
| `auto_absent_service.py` | `run()`: materializes sessions and finalizes held sessions. Uses an advisory lock and writes `job_runs` |
| `face_gallery.py` | Finds the registered student with the most similar face, from a copy in memory |
| `face_queue.py` | Who is waiting for the face engine, so a student can see their place in the line (in memory) |
| `csv_import.py` | Reading and checking a CSV of people, and the next free number; shared by the two imports |
| `teacher_import.py` | Checks a CSV of teachers and creates them with set-up links; also gives the next teacher ID |
| `student_import.py` | Checks a CSV of students; `create` makes students with set-up links (also for admissions) |
| `student_photos.py` | The office's photo of each student: checks and stores it (face-verification.md §8b) |
| `face_images.py` | Decodes pictures sent by browsers, without loading the face models |
| `backup.py` | Backups of the database (`pg_dump`) and the uploaded files, restores and restore tests, used by `app/cli.py` |
| `report_cache.py` | School-wide reports at a large school (500,000+ attendance records): built in a worker thread, kept in memory and refreshed in the background. Smaller schools get live figures |
| `materials.py` | Course materials and their files in `UPLOAD_DIR` |
| `assignments.py` | Assignments, what students hand in, marks and feedback |
| `fees.py` | Fees of classes, students' accounts, payments and receipts |
| `account_setup.py` | First passwords: one that nobody knows, and the link to choose your own |
| `guardians.py` | Which guardian sees which student, their accounts, and the students' held classes |
| `admissions.py` | Admission rounds, applications from the website, decisions, and enrolling the accepted (through `student_import.create`) |
| `guardian_news.py` | What the guardians' evening email tells (reads only) |
| `library.py` | Library catalogue, copies, loans, returns, rules and reminders; fines go through `fees.add_charge` |
| `hostel.py` | Hostels, rooms, places of students and monthly fees; charges go through `fees.charge_students` and `fees.cancel_charges` |
| `hr.py` | Staff records and contracts, leave the office records, everybody's own record |
| `payroll.py` | Months of salaries: the live draft, one-off pay, payslips, the bank list |
| `leave_balance.py` | Paid days of leave, days taken, unpaid days |
| `university.py`, `id_cards.py` | The university's name and logo; what is printed on ID cards |
| `class_content.py` | Shared by materials and assignments: class lists, who may open or change a class, storing files. `api/class_content.py` has the matching route helpers |
| `leave.py` | Leave requests and decisions; calls `apply_leave` for students |
| `domain_errors.py` | `DomainError(code, message, http_status, details)` → `.to_http_exception()` / `.to_legacy_response()` |

Conventions:
- **Services flush and routes commit.** The finalizer is the exception: it commits once per session.
- Routes turn `DomainError` into HTTP errors. Business errors come back as `{"detail": {"code": ..., "message": ..., ...}}`. Legacy clients (face check-in) receive HTTP 200 with `{success: false, code, message}`.

## Key flows

**Student face check-in**
1. `TodayClassSchedule` loads `GET /api/schedules/student/today?envelope=true`. Today's sessions are created on demand, and each one carries `checkin_window` and `my_status`.
2. The student enters the classroom code (or scans the QR, which pre-fills it) and opens the camera. The page gets a single-use challenge from `POST /api/face-recognition/challenge` ("turn your head left/right"), MediaPipe guides the framing, and a burst of unmirrored frames is posted to `POST /api/face-recognition/mark-attendance` with the challenge id and code.
3. `services/face_verification.py` runs the checks in order (lock-out, session/window, presence code, challenge, frame quality, identity against the student's templates, head turn, passive anti-spoofing) using thresholds from the `face_verification` setting, and logs one `face_verification_attempts` row. See [face-verification.md](face-verification.md) §7.
4. `find_checkin_session` and `student_self_checkin` apply the server-side window and present/late rules.

**Teacher register**
1. `GET /api/teacher/subjects/{id}/students-with-attendance` returns the session register (unmarked = `null`) along with `can_edit`.
2. `POST /api/teacher/attendance/bulk-mark` submits only the changed rows. The session becomes held, and late submissions on unrecorded classes need `confirm_held`.

**Admin**
- Session registers and the unrecorded/review list are under `/api/attendance/sessions/*`.
- Single corrections go to `POST /api/attendance`.
- Exclusions and the audit trail are under `/api/attendance/records/{id}/*`.

**Automatic absences**
1. The scheduler calls `auto_absent_service.run()` every 10 minutes. It creates expected sessions for the last 7 days (never before `tracking_start_date`, skipping empty cohorts).
2. It finalizes held sessions after `end + 15 min`, adding `system_auto` absences for enrolled students who have no record (excused for those on approved leave).
3. Admins can trigger it manually with `POST /api/auto-absent/trigger` and see run history at `GET /api/auto-absent/runs`.

**Terms and calendar**
- Admins manage terms in Semester Setup (`/api/admin/semester-config`).
- Holidays, exams and cancellations are calendar events (`/api/calendar/events`). Saving an event reconciles the sessions it covers.

## Sign-in and sessions
- JWT HS256, signed with `SECRET_KEY`. The payload carries `sub` (the user id as a string), `role`, `sid` (the sign-in session) and `exp`. Tokens expire after `ACCESS_TOKEN_EXPIRE_MINUTES` (default 30); `/auth/refresh-token` issues a new one for the same session while the current one still works.
- **Sessions (`services/auth_sessions.py`, table `user_sessions`).** Each sign-in creates a row. `get_signed_in_user` rejects the token once that row is revoked or older than `SESSION_MAX_DAYS` (default 7; refreshing never extends it). Logout revokes the session, changing your password revokes every *other* session, and resetting a password revokes all of them. A token without `sid` (issued before sessions existed, or by the test helper) works until it expires but can't be refreshed.
- **Login throttle (table `login_failures`).** Within 15 minutes: 10 failures per email and address, 50 per email, 300 per address (a campus can share one). Over a limit → 429 with `Retry-After`. Wrong guesses in change-password count too.
- **Behind a reverse proxy**, run uvicorn with `--proxy-headers` and `--forwarded-allow-ips`, otherwise every client shares the proxy's address and its limit.
- **Reset links.** Only the SHA-256 of a reset token is stored, so a link is shown once, when an admin generates it. `forgot-password` emails a link when email is on, and otherwise adds the user to the admins' list.
- The scheduler also prepares the slow school-wide reports at a large school (`report_cache.warm`: shortly after a start, then when they are 6 hours old).
- The scheduler deletes old `login_failures` and ended sessions on each run, so they pile up while it is off.
- The scheduler sends the library's reminders on each run (`library.send_reminders`; each loan remembers which it got).
- `get_signed_in_user` rejects a token whose role differs from the user's role in the database.
- Roles are `admin`, `faculty` (the teacher role; the profile lives in `teachers`) and `student`. Use `has_role(user, "teacher")`, which also matches faculty.
- A missing token returns 403 (FastAPI `HTTPBearer`); an invalid token returns 401.

## Change log
`services/audit_log.py` records who changed people, faculties, subjects, timetable slots, terms, calendar events, settings and attendance bands, in the table `audit_log`. Attendance has its own history (`attendance_audit_log`).
- **Automatic.** A listener on the SQLAlchemy session writes one row per added, changed or deleted object of the models in `TRACKED`, in the same transaction, so a rolled-back change leaves no entry. To cover another model, add it to `TRACKED` and give it a label in `ChangeLogPage.tsx`.
- **Core statements bypass the ORM.** Use `delete_rows(db, Model, *where)` instead of a Core `DELETE`. `record(db, action, obj)` logs an event that isn't a row change (a reset link was issued).
- **Actor.** `get_signed_in_user` calls `set_actor`; without a signed-in user the actor is "System". Resetting a password through a link counts as the account's owner. The name is copied, so it survives the account.
- **Private values** (`_PRIVATE`: salaries and amounts, bank account, PAN, home address, emergency contact) are logged only as changed.
- **Never recorded:** passwords (only that one changed), reset tokens and face data. `is_current` on terms is derived and left out.

## Email
**Off by default.** Nothing is queued or sent unless `EMAIL_ENABLED=true` and `SMTP_HOST` is set, even when SMTP credentials are in `.env`. `FRONTEND_BASE_URL` must be the public address, because the links start with it.
- **Queue (`services/email_outbox.py`, table `email_outbox`).** A request adds a row in its own transaction; the mail is written when it is sent. No text and no reset link is ever stored.
- **Worker.** `email_worker` starts with the app when email is on and `RUN_SCHEDULER` is true. Every 10 seconds it takes up to 20 due mails (`FOR UPDATE SKIP LOCKED`, so several processes are safe) and sends them over one connection in a thread. Password and application mails go before the kinds that can go to thousands: notifications, guardians' summaries and first-password links.
- **Failures.** Retried after 1, 5, 30, 120 and 480 minutes, then given up (`failed_at`). A 5xx refusal of the address or message is final at once. Delivery is at-least-once: a crash between sending and recording repeats that mail after 15 minutes.
- **What is sent:** a reset link after "Forgot password" (at most 3 an hour per account; earlier links keep working), a notice after a password change, and a copy of a notification when the sender ticks "Also send by email"; to everyone who gets an account, a link to choose their first password; to applicants, that their application arrived and what the office decided (domain-rules.md §15); to guardians, an evening summary (§14, `services/guardian_news.py`). Applicants have no account, so their row names the application instead of a user. Deactivated accounts get nothing. Links always stay inside the app.
- **First-password links.** Whatever makes a set-up link for the office (adding a student, teacher or admin, importing students or teachers, enrolling an applicant, adding a guardian, a guardian's new link) also queues `account_setup`. The mail gets a link of its own, because the office's isn't stored; choosing a password ends both. If that already happened, nothing is sent.
- **Guardians' summaries.** After `GUARDIAN_EMAIL_HOUR` the scheduler queues, once a day, one mail for each guardian with possible news since the last time (at most 7 days back). When it was last done is in `job_runs` (`guardian_summaries`). If nothing is left to tell when the mail is written, such as a fee paid since, it is dropped.
- With email off, "Forgot password" puts the request on the admins' list instead.
- The scheduler deletes finished rows after 30 days.

## Configuration (`backend/.env`, `Settings`)
- `DATABASE_URL` (asyncpg), `DATABASE_URL_SYNC` (psycopg2, used by Alembic)
- `SECRET_KEY`, `ALGORITHM`, `ACCESS_TOKEN_EXPIRE_MINUTES`
- `ALLOWED_ORIGINS` (a JSON list)
- Face engine: `INSIGHTFACE_DET_SIZE` (default 640; 320–480 is faster for webcam selfies), `FACE_MAX_CONCURRENCY` (face-engine calls running at once, default 2), `ANTISPOOF_MODEL_DIR` (empty = `backend/models/anti_spoof`), `FACE_RECOGNITION_TOLERANCE` (legacy `compare_embeddings` only). `DEVELOPMENT_MODE` is ignored (the mock face mode was removed) and is kept only so existing `.env` files still load. Verification thresholds live in the `face_verification` system setting.
- `UPLOAD_DIR` (default `uploads`, inside the folder the server starts in): course materials, assignment files and applicants' documents. `MAX_FILE_SIZE` in bytes (default 25 MB); `frontend/Caddyfile` lets requests up to 30 MB through, so raise both
- `EMAIL_ENABLED` (default false), `SMTP_HOST`, `SMTP_PORT` (587), `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` ("Name <address>"; empty = `SMTP_USER`), `SMTP_SECURITY` (`starttls`, `ssl` or `none`)
- `GUARDIAN_EMAIL_HOUR` (18): guardians get their summary after this hour (`APP_TIMEZONE`)
- `FRONTEND_BASE_URL`: address used in reset links and emails (default `http://localhost:8080`)
- `SESSION_MAX_DAYS` (default 7): how long one sign-in can last
- `SQL_ECHO` (default false): log SQL statements. Parameters are never logged
- `DEBUG` (default false): gates the debug routes (`/api/__routes`, `/subjects/debug-*`), which also require admin
- `ENABLE_AUTO_ABSENT_SCHEDULER` and `RUN_SCHEDULER`: both must be true for the scheduler to start
- `BACKUP_DIR` (default `backups`, inside `backend/`), `BACKUP_KEEP` (14), `BACKUP_HOUR` (2), `BACKUP_MAX_AGE_HOURS` (0 = `GET /api/health` doesn't check backups), `PG_BIN_DIR` (folder with `pg_dump` and `pg_restore`; empty = PATH, or the newest installed one on Windows)
- `APP_TIMEZONE` (default `Asia/Kathmandu`)

Business policy (minimum %, check-in window, grace, edit window, weekly off-day) lives in the database (`system_settings`), not in env vars.

## Backups
A backup is a compressed `pg_dump` of the whole database plus a copy of the uploaded files. Uploaded files never change, so each is copied once, into `<database>-files/` next to the dumps; `<dump name>.files` lists the ones a dump needs, and a copy is deleted when no kept backup lists it. Tables with uploaded files are in `FILE_TABLES` in `backup.py`; a test fails if one is forgotten. Run from `backend/`:
- `python -m app.cli backup` writes `<database>-<UTC time>.dump` to `BACKUP_DIR`, copies new uploaded files, checks that the dump is readable, then deletes all but the newest `BACKUP_KEEP` of that database. A failed backup deletes nothing and exits with an error.
- `python -m app.cli test-backup` restores the newest one into a temporary database, counts the rows, checks that the backup has every uploaded file the database refers to, at its full size, and drops the database. Run it regularly: only a restored backup is a proven one.
- `python -m app.cli restore --file <file> --into <new database>` never touches an existing database. It copies the uploaded files that `UPLOAD_DIR` lacks back into it and never replaces one, so run it where the backend will run, and keep the `-files` folder next to the dump. Afterwards point `DATABASE_URL` and `DATABASE_URL_SYNC` to the new one, run `setup-db` and restart.

- `python -m app.cli run-backups` keeps running: a backup every night after `BACKUP_HOUR`, tried again every 10 minutes if it fails, and a restore test once a week. It writes `status.json` next to the files for `GET /api/health`. The server setup in [deployment.md](deployment.md) runs it.

Copy the files to another machine. They contain personal data, face data and password hashes, so protect them like the database. Copy the whole folder: a dump without its `-files` folder has no uploaded files. All three commands warn about uploaded files that are missing or damaged. **Not in a backup:** `backend/.env` (keep `SECRET_KEY` safe elsewhere).

## Running locally
First time: copy `backend/env.example` to `backend/.env`, then run `python -m app.cli setup-db` and `create-admin` (see the README).
- **Backend:** `cd backend && venv/Scripts/python.exe -m uvicorn app.main:app --reload --port 8000`. On Linux or macOS use `venv/bin/python`. Importing the app loads the face engine (two InsightFace models + two anti-spoof models), which takes about 5–6 s; the first run downloads `buffalo_l` to `~/.insightface`.
- **Database migrations:** `cd backend && venv/Scripts/python.exe -m alembic upgrade head`.
- **Frontend:** `cd frontend && npm run dev`. It serves on :8080 and proxies `/api` to :8000.
- **Today's state:** the local DB has the term "Autumn 2026" (2026-09-13 to 2027-01-15), so classes are live. If no term covers the current date the app reports `between_terms`; create a term in Semester Setup to see classes. Local logins are in [testing.md](testing.md).
