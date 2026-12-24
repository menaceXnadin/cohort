# Known issues and technical debt

Last updated 2026-12-24, after student import and backups were added (`f20261230_setup_links`).

## Operational state
- **Local term and tracking start (changed 2026-10-18 for the landing-page screenshots).** The term "Autumn 2026" (id 5, 2026-09-13 to 2027-01-15, exam window 2027-01-04 to 2027-01-15) was created through the API, so the app is no longer `between_terms`. `tracking_start_date` in `system_settings.attendance_policy` was moved from 2026-10-18 to 2026-09-13 **directly in the DB** (the API refuses to change it). About 11,000 attendance records were then written through the session-register API for held sessions from 2026-09-13, plus a holiday on 2026-10-11 and 9 extra Computer Science semester 1 students. Six past sessions were left unrecorded on purpose. If no term covers the date you run on, the app reports `between_terms`: no classes, check-in closed, auto-absent idle.
- **Most timetable rows have no teacher.** Only 30 of 2,160 `class_schedules` rows have a `teacher_id`, so most sessions can only be recorded or resolved by an admin. The unrecorded endpoint reports `schedules_without_teacher`.
- **Dummy data.** All data in the local `attendancedb` is dummy data, and the owner doesn't mind losing it.
- **No faces enrolled locally (wiped 2026-10-18).** All face data was cleared **directly in the DB**: `face_templates`, `face_challenges`, `face_verification_attempts` and `face_enrollment_events` are empty, and every student has `face_encoding`, `face_registered_at`, `face_model` and `face_consent_at` set to NULL with `face_enrollment_status='none'`. Every student has to enrol again before they can check in with their face. Attendance records (including the `student_face` ones) were not touched.

- **Backups stay on the same server.** `deploy/` makes them every night, but copying them to another machine must be set up by hand ([deployment.md](deployment.md#backups)). Files are not encrypted, and uploads are not included. Outside `deploy/`, nothing starts backups.
- **Set-up links aren't emailed.** After a student import the admin hands out the links from the downloaded file. Only students can be imported, not teachers.

## Data model and schema
- **Model drift.** Models outside the redesigned tables don't match the live DB exactly; `compare_metadata` reported 94 differences on 2026-10-18, none in the redesigned tables. The reconciled tables are `attendance_records`, `students`, `class_schedules`, `semester_configurations` and the new tables. Never run `alembic revision --autogenerate` without reviewing every operation, because it would propose destructive changes.
- **Alembic alone can't build an empty database.** The chain has 4 root migrations that assume existing tables. `python -m app.cli setup-db` works around it by starting from a baseline dump. Squashing the chain would be cleaner.
- **Class moves before `y20261224_cohort_history` were not recorded.** Later ones are in `student_cohort_periods`.
- **Results:** students aren't notified when results are published, and each sheet is published on its own.
- **Attendance can't be required for retakes yet.** A setting for it needs the students on the registers, check-in, automatic absences and percentages of the class they retake with.
- **The transcript and the admit card have no university name, logo or signature line.** Nothing stores them yet.
- **Exams:** scheduled one at a time (no import or automatic timetable). Teachers aren't notified about them. A holiday added later, or a changed exam period, doesn't flag exams already scheduled. The marks sheet doesn't show who wasn't allowed to sit.
- **Leave:** whole days only, no attached documents (the app stores no files), and admins can't enter leave for someone else. Teacher leave doesn't cancel classes or assign a substitute, and a future class can't be cancelled from the pages, only on its day.
- **The table `marks` is dead.** `result_sheets` and `student_results` replace it; a few legacy routes still read it.
- **A promotion can't be undone as a whole.** Correct students one by one, or restore a backup.
- **Legacy tables kept.** `academic_years`, `class_schedule_templates`, `academic_calendar_config` (deprecated; writes return 410) and `event_attendance`. `event_sessions`/`session_attendance` are used by the admin academic-calendar page. `classes`, `face_recognition_logs`, the `students_backup_*` tables and the view `student_attendance_summary` were dropped by `q20261212_schema_cleanup`, along with the duplicate indexes and constraints.
- **Subjects without a faculty.** 120 local subjects have `faculty_id` NULL. The API allows it, so the column stays nullable; they never appear in a faculty's timetable or roster.
- **Student users without a profile.** 41 local users with role `student` have no `students` row. They can log in but every student endpoint returns 404. This is a data problem, not fixed by a migration.

## Backend
- **The server setup has only run on a local computer.** `deploy/` was tested there with a local certificate; a public certificate, real load and an outside monitor are untested. See [deployment.md](deployment.md#before-real-students-use-it).
- **Email is off and never tested against a real mail provider.** The queue and worker are tested with a fake server. Before turning it on, set the SMTP settings and `FRONTEND_BASE_URL`, then try "Forgot password" with your own account. Teachers' class messages are not emailed.
- **The admin calendar shows an event of several days only on its first day.** `AcademicCalendar.tsx` places events by `start_date`. The days it covers are still handled correctly for classes and attendance.
- **"Total Records" in the Analytics CSV export is always 0.** It reads `system.total_records`; the API sends `total_attendance_records` (last 30 days).
- **A new term has no classes until it gets a timetable.** Copy one in Schedules before the term starts; nothing reminds the admin yet.
- **Past terms have no timetable locally.** Rows that existed before `a20261225_timetable_term` were shared by every term and all went to Autumn 2026. Past sessions and attendance are unaffected.
- **Inactive timetable rows still count** when deciding which cohorts a teacher can see.
- **Public read endpoints.** `/schedules/today` now requires login; the remaining unauthenticated reads are listed below.
- **Old calculators.** `accurate_attendance_calculator.py`, `academic_calculator.py`, `session_metrics_service.py` and `streak_badge_system.py` are now thin delegates to `attendance_metrics`; new code should call `attendance_metrics` directly. `subject_tallies` in `accurate_attendance_calculator.py` is a batch helper still used by analytics.
- **`services/system_monitor.py` is dead code.** It imports models that don't exist (`ProcessingQueue`, `SystemMetrics`). Its call from `get_current_user` was removed; don't wire it back in. Delete it when convenient.
- **School-wide reports are slow to count at 50,000 students.** On the 15.9M-record load database: subject-wise ~11 s, top performers ~18 s and insights ~15 s together; class averages and `/attendance/summary` ~10 s; streak leaderboard ~32 s. At a large school `services/report_cache.py` counts them in the background and keeps them, so the pages open in under a second or two with figures up to 15 minutes old (older ones are shown with a note while new ones are counted). Someone still waits for the first count of a report the scheduler doesn't prepare (another term, class averages, summary, leaderboard), after a change to the attendance rules, or in the first minute after a restart. A correction or a changed term also takes up to 15 minutes to show there. Live and not kept: `/analytics/dashboard-summary` ~1 s, `/analytics/attendance-trends` ~1.6 s, `/sidebar/stats` ~3 s (no page uses it). Exact live figures would need counters maintained by `attendance_recording.py`.
- **Dashboard totals are estimates on large tables.** `/dashboard/stats`, `/sidebar/stats` and an unfiltered `/attendance` use PostgreSQL's row estimate once a table has 100,000+ rows, since an exact count of 10M+ rows takes seconds.
- **Untested concurrency.** Truly simultaneous writes are protected by row locks and unique constraints, but they aren't load-tested.
- **Unauthenticated reads:** `/faculties/`, `/face-recognition/service-status` and the two academic-calendar GETs.
- **`RecordResult` has no per-student outcome.** Routes derive created/updated/unchanged from a snapshot. Adding `outcomes` to the service would simplify the routes.

## Face verification
- **Check-ins wait in line.** The face engine is the limit (about 2 students per second on a 16-core CPU). Several classes starting together share it. Students see their place in the line and the time left. More cores, or a graphics card, are the way to go faster.
- **Thresholds are uncalibrated defaults.** `match_threshold` 0.45 and `antispoof_threshold` 0.70 have not been tuned on real webcam captures. Anti-spoof scores move a lot with framing (a real crop scored 0.38 at `det_size` 320). Run `backend/scripts/calibrate_face_threshold.py` on labelled photos and adjust the `face_verification` setting before relying on it.
- **`buffalo_l` is non-commercial.** InsightFace's pretrained models are licensed for non-commercial research only. A commercial deployment needs a licence or another recognition model (and re-enrolment of everyone).
- **ONNX Runtime spinning.** Two ONNX sessions run back to back were ~2.5× slower with intra-op thread spinning on; the engine re-creates the detection and recognition sessions with spinning off because `FaceAnalysis` doesn't pass session options through. Keep this if you touch the engine.
- **JSON `null` vs SQL NULL.** `students.face_encoding` is `JSON(none_as_null=True)` so assigning `None` writes SQL NULL. Without it, `face_encoding IS NOT NULL` (gallery, live recognition, the partial index) would count reset or deleted students as enrolled.
- **`.env` keys must match a setting.** pydantic-settings rejects unknown keys in `backend/.env`, so `development_mode` stays as a deprecated, ignored field until the `.env` line is removed.
- **Presence codes need staff on screen.** Most sessions have no teacher, so an admin must display the code (or switch `require_presence_code` off) for those classes.

## Frontend
- **`frontend/tsconfig.app.json` keeps gaining `"ignoreDeprecations": "6.0"`**, probably added by an editor running a newer TypeScript. TypeScript 5.6.3 rejects it (TS5103) and `tsc` then checks nothing. Remove the line if it reappears.
- **Little browser testing of the attendance flows.** On 2026-10-18 every portal was opened in headless Chrome with live data (login for all three roles, teacher register, unrecorded panel, student check-in page), but registers were filled through the API, not the UI. Session registers, the unrecorded panel and check-in-window UX are otherwise covered only by the type check, lint, build and backend contract tests.
- **Screenshots still show the old name.** The product was renamed from AttendAI to Cohort on 2026-12-12, but the screenshots in `docs/images/screenshots/` (used by the README and the landing page) still show "AttendAI" and the old logo. Retake them once the Cohort logo is in place.
- **Stale lockfile.** `bun.lockb` is out of date; the project uses npm.
- **Entry chunk is still ~570 kB** (Vite warns above 500 kB) after route code-splitting: react-dom, `@fluentui/react-icons`, the `api` client, TanStack Query and the eager landing and login pages. The admin, teacher and student portals are lazy chunks.
- **Admin dashboard "Recent activity" shows "—" for most times.** `GET /attendance` returns only `timeIn`, which register and admin entries usually lack, and no creation time, so the list can't show or sort by when an entry was made. Adding `created_at` to that payload (additive) would fix it.
- **Analytics counts don't match their percentages.** In `AdvancedAnalyticsDashboard`, the subject table shows `present/total_classes` next to the server percentage (which counts late as attended and leaves excused out), and the week/month "Attended" figures show `present` only. `dashboard-summary` already returns `attended` and `considered`; `/analytics/subject-wise` would need them added.
