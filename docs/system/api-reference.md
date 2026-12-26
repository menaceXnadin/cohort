# Cohort API reference

Endpoint map for the FastAPI backend, written for developers and AI coding agents who need to find
or change an endpoint without reading the whole backend. The route inventory below was generated
by walking `app.routes` (2026-10-18; the face-verification redesign removed the `face-testing` router and added the enrolment, challenge, policy, presence-code and attempts routes). Where a table and the code disagree, the code
wins.

- App entry: `backend/app/main.py`. Routers: `backend/app/api/routes/*.py` plus `backend/app/api/calendar.py`.
- Auth dependencies: `backend/app/api/dependencies.py`. Business rules are in `backend/app/services/*`.
  Routes parse input, check guards, call services, commit, and translate `DomainError`.
- Frontend wrapper: `frontend/src/integrations/api/client.ts` (`export const api = { auth, students, ... }`,
  `API_BASE = '/api'`, Vite proxies `/api` to `http://127.0.0.1:8000`). Each section names the main namespace.
- Interactive schema: `/docs` (Swagger) and `/redoc` on the running backend.

---

## 1. Conventions

### 1.1 Base URL and paths
- Every router is mounted under `/api`. `admin_calendar_config` has `/api` in its own prefix; the
  others get it from `include_router(..., prefix="/api")`. Only `/` and `/health` are outside `/api`.
- Paths in the tables leave out the `/api` prefix. Some collection routes are defined with a
  trailing slash (`/students/`, `/faculties/`, `/subjects/`, `/admins/`, `/teachers/`, `/notifications/`,
  `/admin/semester-config/`). Others have none (`/attendance`, `/schedules`, `/classes`).
  FastAPI 307-redirects the other spelling, so call the exact path.
- Dates are `YYYY-MM-DD`, times `HH:MM`, in the app timezone (`Asia/Kathmandu`, via `app.core.clock`).
  Datetimes are ISO strings in local time.

### 1.2 Authentication
- `POST /api/auth/login` with `{email, password}` returns `{access_token, token_type: "bearer", user: {id, email, full_name, role, is_active, created_at, updated_at}}`.
- Send `Authorization: Bearer <token>`. The JWT claims are `sub` (users.id as a string), `role` and `sid` (sign-in session).
  Lifetime is `settings.access_token_expire_minutes` (default 30). `POST /auth/refresh-token` needs a
  token that is still valid. Logout ends the session, so its tokens stop working at once
  (architecture.md, "Sign-in and sessions").
- `get_signed_in_user`, on which every guard builds, returns 401 when the token is invalid or expired, its session has ended, the user is missing or
  inactive, or the token's role differs from the DB role. Messages: "Could not validate credentials",
  "User not found", "Inactive user", "Role mismatch".
- **No `Authorization` header gives 403 `{"detail":"Not authenticated"}`** (FastAPI 0.116
  `HTTPBearer`). A non-Bearer scheme also gives 403. A wrong role gives 403
  ("Not enough permissions" / "Admin access required" / ...). The client renews tokens
  before they expire; a 401 signs the user out, a 403 doesn't.

### 1.3 Roles and guards
The stored roles are `admin`, `faculty` (the teacher role), `student` and `guardian`. `has_role(user, "teacher")`
also matches `faculty`. Always use `has_role`/`role_of`: `user.role` is an enum, so `== "admin"` is always False.

| Guard (tables) | Dependency | Meaning |
|---|---|---|
| `public` | none | No token needed |
| `signed in` | `get_signed_in_user` | Anyone signed in, guardians too. Only for a person's own sign-in |
| `guardian` | `get_current_guardian` | role guardian. Which students: `guardians.linked_student` |
| `auth` | `get_current_user` | Any authenticated user except guardians (403). Many handlers restrict further in code (noted as `auth→...`) |
| `admin` | `require_admin_role` | role admin |
| `admin+` | `get_current_admin` | role admin **and** an `admins` profile row (404 "Admin profile not found" otherwise) |
| `perm:x` | `require_permission("x")` | admin with permission `x` (domain-rules.md §9). 403 `{detail: {code: "permission_required", permission, message}}` otherwise |
| `staff:x` | `require_staff("x")` | any faculty user (ownership checked in the handler), or an admin with permission `x` |
| `staff` | `require_teacher_or_admin` (= `require_admin_or_teacher`) | admin or faculty. Session endpoints also check ownership (`not_session_teacher` 403) |
| `teacher` | `get_current_teacher` | faculty role + `teachers` row (404 otherwise). **Admins get 403** on `/teacher/*` |
| `student` | `get_current_student` | student role + `students` row |
| `debug` | `require_debug_admin` | 404 unless `settings.debug`, then admin only |
| `scope` | `resolve_student_scope()` in handler | student: self only; teacher: students in cohorts (faculty_id+semester) they have a schedule row for; admin: anyone; otherwise 403 |

`require_roles(*roles)` builds a guard for any set of roles.

### 1.4 Error shapes
| Case | Status | Body |
|---|---|---|
| Missing token / non-Bearer | 403 | `{"detail": "Not authenticated"}` |
| Bad/expired token | 401 | `{"detail": "Could not validate credentials"}` (+ `WWW-Authenticate: Bearer`) |
| Pydantic validation | 422 | `{"detail": [{loc, msg, type, ...}]}` |
| Legacy `HTTPException` | 4xx | `{"detail": "<string>"}` |
| `DomainError` via `err.to_http_exception()` (analytics, calendar, streaks, metrics routes) | `err.http_status` | `{"detail": {"code", "message", "details": {...}}}` |
| `DomainError` in `attendance.py` / `teacher_dashboard.py` | `err.http_status` | `{"detail": {"code", "message", "details": {...}, ...details flattened}}`, e.g. `detail.session_id`, `detail.slots`, `detail.students_without_record` |
| Per-entry validation (`validation_failed` from the service) | **400** | `{"detail": {"code": "invalid_entries", "message", "errors": [{student_id, code, message}], "session_id", ...}}`. The teacher routes also add `invalid_students: [{student_id, reason}]` |
| Register conflicts | 409 | `detail.code` in `confirm_held` (+`students_without_record`), `session_cancelled`, `ambiguous_session` (+`slots`), `session_not_started`, `already_cancelled`, `not_cancelled`, `not_flagged`, `slot_taken`, `session_overlap`, `session_conflict` |
| Face check-in business rejection | **200** | `{"success": false, "message", "code", "attendance_marked": false, ...}` (`err.to_legacy_response()`) |
| Retired endpoint | 410 | `{"detail": "<message>"}` |

- `DomainError` (`backend/app/services/domain_errors.py`) has fields `code`, `message`,
  `http_status` (default 400) and `details`. Helpers: `not_found` (404), `forbidden` (403),
  `conflict` (409), `invalid` (422). Services raise 422 for `reason_required`, `invalid_time_range`,
  `not_expected` and similar codes, and routes pass that status through.
- **404 handling:** `@app.exception_handler(404)` in `main.py` returns a generic
  `{"detail": "The requested resource was not found"}` only for unknown routes (Starlette's default
  "Not Found"). An explicit `HTTPException(404, detail=...)` raised by an endpoint keeps its `detail`,
  so structured codes such as `session_not_found`, `record_not_found`, `term_not_found` and
  `before_tracking_start` reach the client (covered by `tests/test_app_wiring.py`).

### 1.5 Domain vocabulary
- Session `status`: `scheduled | held | cancelled`. `kind`: `regular | makeup`.
  `class_sessions` rows are materialized on demand from the timetable for dates up to today inside an active term.
- Record `status`: `present | late | absent | excused` (`excused` is admin-only, except for students on approved leave). `null` means unmarked;
  unmarked is never read as absent.
- Record `source`: `teacher | admin | student_face | system_auto | legacy`. Records have
  `excluded_from_metrics` and `exclusion_reason`.
- `term_state`: `active | between_terms | no_terms`. Term row `state` (semester-config only):
  `current | upcoming | past | inactive`.
- `day_status` (student today): `instructional | holiday | weekly_off | exam | between_terms`, plus
  `no_cohort` for a student without a faculty.
- Calendar day status (`/attendance/calendar`, `/student-calendar/*`): `present, absent, partial,
  excused, cancelled, unrecorded, no_class, future, holiday, weekly_off, exam, between_terms`.

### 1.6 Other gotchas
- CORS allows GET/POST/PUT/PATCH/DELETE/OPTIONS. Allowed origins are the local dev ports plus
  anything listed in `ALLOWED_ORIGINS` (`backend/.env`).
- Routes own the transaction: services flush, routes `commit()`, and roll back on `DomainError`.
  Some GETs commit because they materialize sessions (`/attendance/sessions`, `/schedules/today`,
  registers, ...).

---

**Every admin write needs a permission**, whatever the tables below say about the role: students `manage_students`; admissions `manage_admissions`; teachers and assignments `manage_teachers`; faculties, subjects, classes, schedules, calendar events, event sessions and terms `manage_academics`; attendance, sessions, event-session attendance and auto-absent `manage_attendance`; marks and grading rules `manage_results`; exams `manage_exams`; fees `manage_fees`; the library `manage_library`; hostels `manage_hostel`; staff and salaries `manage_hr`; decisions on leave `manage_leave`; settings, thresholds and the university `manage_settings`; notifications `send_notifications`; admins `manage_admins`. Reads need only the role, except `/admins/*`, `/audit-log`, `/leave`, `/fees`, `/admissions`, `/hostels`, `/hr`, `/id-cards` and `/library` (all but the catalogue).

## 2. Endpoints by router

Purpose lines are condensed from handler docstrings and code. DEPRECATED = still served but
superseded; 410 = retired.

### 2.1 Auth — `routes/auth.py` — `api.auth`
| Method | Path | Guard | Purpose |
|---|---|---|---|
| POST | /auth/login | public | Email+password → token + user; starts a session. 401 "Incorrect email or password" / "Account is inactive". 429 + `Retry-After` after repeated failures |
| POST | /auth/register-student | admin+ | DEPRECATED legacy student creation (does not set faculty_id/semester/batch). Needs `user.password` (422 without). The UI uses `POST /students/` |
| GET | /auth/me | signed in | Current user. For admins `permissions` lists what they may change (also in the login and refresh responses); `null` for other roles |
| POST | /auth/logout | signed in | End this session |
| POST | /auth/refresh-token | signed in | New token for the same session (same `Token` shape). 401 once the session has ended |
| POST | /auth/change-password | signed in | `{current_password, new_password}` (≥8 chars). 400 wrong or unchanged password, 429 throttled. Signs out the user's other sessions |
| POST | /auth/forgot-password | public | Always answers the same for known and unknown emails. `delivery` is `"email"` when the server emails a link (at most 3 an hour), or `"admin"` when the request goes on the admins' list (changes nothing while a request or link is still valid) |
| POST | /auth/admin/generate-reset-link | admin | Needs `manage_students` (also for guardians), `manage_teachers` or `manage_admins`, depending on whose account it is. Issue a reset link (1 hour, single use). Returned only here; earlier links stop working |
| GET | /auth/admin/reset-requests | admin | Open requests for the kinds of account the caller may reset (not the set-up links of imported students), with server-computed expiry flag. `token` is always `null` |
| POST | /auth/reset-password | public | Set a new password with a valid reset or set-up token. Ends the account's other links and signs the user out everywhere |

### 2.2 Students — `routes/students.py` — `api.students`
| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /students/ | auth | `skip`,`limit` (1–1000). Admin: all. Teacher: only cohorts they teach. Student: only self. Screens for staff use `/students/list` |
| GET | /students/list | staff | One page `{total, items}`, items as in `GET /students/`. `search` (≤ 100; name, student ID, email, phone, faculty, batch), `faculty_id`, `semester` and `year` (repeatable), `batch`, `face` (`registered`, `not_registered`, `reset`, `deleted`), `without_photo` (`true` = only students without the office's photo), `removed` (`true` = only removed students; otherwise they are left out), `sort` (`name`, `semester`, `year`, `batch`), `descending`, `skip`, `limit` (1–200, default 50). Teachers: only cohorts they teach |
| GET | /students/summary | staff | `{total, without_face, without_photo, by_faculty: [{faculty_id, count}], batches, removed}` of the same students. Removed students count only in `removed` (and their batch is listed) |
| GET | /students/{student_id} | auth | One student. Teachers: only cohorts they teach. Students: only their own |
| POST | /students/ | admin | Create user + student. Without `user.password` the response has `setup_url` and `link_expires_at` (shown once, `null` otherwise): the link with which the person chooses their own. `faculty_id` required; `student_id` auto-generated when omitted; email and student_id must be unique. `photo` (base64 or data URL) is required: 422 `photo_required`, `photo_unreadable`, `photo_unclear` (`details.issues`) |
| POST | /students/photos/check | perm:manage_students | `{photo}` → `{ok: true}`, or the same 422 errors. Saves nothing |
| POST | /students/photos | perm:manage_students | `{student_id, photo}` with the student ID (`CSCI2026001`, not the row id): add or replace that student's photo → `{id, photo_at, matches_registered_face}` (null without a registered face). 404 `student_not_found` |
| PUT | /students/{student_id}/photo | perm:manage_students | `{photo}`: the same for one student |
| GET | /students/{student_id}/photo | auth+scope | The photo (JPEG): admins, the student, teachers of the class. 404 `no_photo` |
| POST | /students/import/check | perm:manage_students | `{csv}` (the file's text) → `{ready, existing, problem_count, problems: [{line, message}] (first 200), ignored_columns, classes: [{faculty, semester, students}], sample}`. Changes nothing. 422 `unreadable_file` |
| POST | /students/import | perm:manage_students | `{csv, expected}` (`expected` = `ready` from the check) → `{created, existing, links_expire_at, accounts: [{student_id, full_name, email, faculty, semester, setup_url}]}`. All or nothing; the links are returned only here. 422 `unreadable_file`, `file_has_problems`; 409 `students_changed`, `nothing_to_import`. Rules: domain-rules.md §3c |
| PUT | /students/{student_id} | auth→admin/self | Admin: any field, validated. Student: own contact fields only (phone_number, emergency_contact, profile_image_url). A changed protected field → 403. Changing faculty or semester moves the student from today and keeps the old class in their history; `correct_mistake: true` changes it without recording a move. `graduated_on: null` undoes a graduation |
| GET | /students/{student_id}/class-history | auth+scope | `{periods: [{faculty_id, faculty_name, semester, start_date, end_date, reason, changed_by}]}`, current class first (`end_date` null) |
| DELETE | /students/{student_id} | perm:manage_students | Default removes the student: login deactivated, signed out everywhere, on no register, everything kept. `?hard=true` deletes only when there are no attendance records (409 otherwise) |
| POST | /students/{student_id}/restore | perm:manage_students | Undo a removal → `{id, is_active: true}`. Same class and password as before; old sign-ins stay ended |
| GET | /students/{student_id}/notes | admin/teacher+scope | Staff notes, newest first (`skip`, `limit` 1–200): `[{id, note, author_name, created_at}]`. Students get 403 |
| POST | /students/{student_id}/notes | admin/teacher+scope | `{note}` (1–5000 chars) → 201. Notes can't be edited or deleted |
| GET | /students/{student_id}/face | admin | Face enrolment status, template poses and the last 50 enrolment events (face-verification.md §8) |
| POST | /students/{student_id}/face/reset | admin | `{reason}` (≥3 chars, else 400 `reason_required`). Deletes the templates; status `reset`, so the student can enrol again |

Student payloads never contain embeddings: `face_encoding` is always `null`. They carry `face_registered`, `face_registered_at` and `face_enrollment_status` (`none` / `enrolled` / `reset` / `deleted`), `photo_at` (when the office's photo was added, or null), and `graduated_on` (null until the student graduates).

### 2.3 Admins — `routes/admins.py`
| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /admins/ | perm:manage_admins | List admins by name, deactivated ones included (`skip`,`limit`) |
| GET | /admins/{admin_id} | perm:manage_admins | One admin |
| POST | /admins/ | perm:manage_admins | `{name, user: {email, full_name, password?}, admin_id?, department?, permissions?}`. `permissions` defaults to students, teachers, academics and attendance; an unknown name → 422. `setup_url` and `link_expires_at` as for `POST /students/` |
| PUT | /admins/{admin_id} | perm:manage_admins | Changes only the fields sent: `name`, `department`, `admin_id`, `permissions`, `is_active`. 400 for your own permissions or deactivating yourself |
| DELETE | /admins/{admin_id} | perm:manage_admins | Deactivate (profile kept, signed out everywhere). Undo with `PUT {is_active: true}` |
| GET | /admins/me | admin+ | The caller's own admin profile (registered before `/{admin_id}`) |

### 2.4 Teachers (admin management) — `routes/teachers.py` — `api.teachers` (`/teachers/me` via `api.teacher`)
| Method | Path | Guard | Purpose |
|---|---|---|---|
| POST | /teachers/ | admin | Create teacher account (201). `setup_url` and `link_expires_at` as for `POST /students/` |
| POST | /teachers/import/check | perm:manage_teachers | `{csv}` → as `/students/import/check`, with `faculties: [{faculty, teachers}]` (`faculty` null = none given) instead of `classes` |
| POST | /teachers/import | perm:manage_teachers | `{csv, expected}` → `{created, existing, links_expire_at, accounts: [{teacher_id, full_name, email, faculty, setup_url}]}`. All or nothing; the links are returned only here. 422 `unreadable_file`, `file_has_problems`; 409 `teachers_changed`, `nothing_to_import`. Rules: domain-rules.md §3d |
| GET | /teachers/list | admin | One page of the teachers by name: `{total, items}` (`search`: name, teacher ID, email or department; `faculty_id`; `removed`: `true` = only removed teachers, who are otherwise left out; `skip`, `limit` ≤ 200, default 50) |
| GET | /teachers/ | auth | List teachers (`skip`,`limit`,`faculty_id`,`search`: name or teacher ID, active accounts only). `phone_number` is null unless the caller is an admin or that teacher |
| GET | /teachers/me | auth→faculty | Own teacher profile |
| PUT | /teachers/me | auth→faculty | Update own contact fields (`phone_number`, `office_location`); other fields are ignored |
| GET | /teachers/{teacher_id} | auth | One teacher |
| PUT | /teachers/{teacher_id} | admin | Update teacher |
| DELETE | /teachers/{teacher_id} | perm:manage_teachers | Remove the teacher (204): login deactivated, signed out everywhere, profile, classes and records kept. `?hard=true` deletes for good, 409 when other records refer to them |
| POST | /teachers/{teacher_id}/restore | perm:manage_teachers | Undo a removal → `{id, is_active: true}`. Same password and classes as before; old sign-ins stay ended |
| GET | /teachers/stats/count | admin | `{total_teachers, removed}`: current and removed teachers (optional `faculty_id`) |
| GET | /teachers/{teacher_id}/assignments | admin | Schedule rows assigned to the teacher in the timetable in use, or in `term_id` |
| POST | /teachers/{teacher_id}/assignments | admin | Assign: sets `class_schedules.teacher_id`. 409 for a removed teacher |
| DELETE | /teachers/{teacher_id}/assignments/{schedule_id} | admin | Unassign: sets `teacher_id = NULL` (204) |
| GET | /teachers/schedules/unassigned | admin | Schedule rows without a teacher (`faculty_id`, `semester`, `term_id`; default: the timetable in use) |

### 2.4a Promotions — `routes/promotions.py` — `api.promotions`
| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /promotions/{faculty_id} | admin | What promoting today would do: `{faculty_id, faculty_name, duration_semesters, classes: [{semester, to_semester, students}], total_students, warnings: [{code, message}]}`. `to_semester` null = graduates |
| GET | /promotions/{faculty_id}/students | admin | `semester`, `search`, `skip`, `limit` (1–200). `{total, students: [{id, student_id, name}]}`, to choose who repeats |
| POST | /promotions/{faculty_id} | admin (`manage_students`) | `{repeating_student_ids, expected_students, accepted_warnings}` → `{promoted, graduated, repeating}`. 409 `confirm_promotion` (`details.warnings`) or `students_changed`; 400 `unknown_students` (domain-rules.md §3b) |

### 2.4b Results — `routes/results.py` — `api.results`
A class is addressed by `term_id`, `faculty_id`, `semester`, `subject_id` (query on GET, body otherwise). Every change returns the sheet as it is afterwards. Rules: domain-rules.md §10.

| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /results/classes | staff | `term_id` (default: current, else last), `faculty_id`, `semester`, `status`, `skip`, `limit` (1–200). `{term_id, terms, total, classes: [{…class, names, teachers, status, note, students_entered}]}`. Teachers get their own classes |
| GET | /results/sheet | staff | `{…class, names, teachers, status, note, rules, submitted_at, published_at, can_edit, can_publish, can_return, students: [{student_id, student_number, name, in_class, retake, earlier_internal: {marks, max} \| null, internal_marks, final_marks, final_absent, percentage, letter, grade_points, passed}]}`. Grades are null while marks are missing. 403 `not_your_class`, 404 `class_not_found`, 409 `term_not_started` |
| PUT | /results/sheet | staff:manage_results | `{…class, entries: [{student_id, internal_marks?, final_marks?, final_absent}]}`, only changed students. All or nothing: 400 `invalid_entries` (`details.errors: [{student_id, message}]`), 409 `sheet_locked` |
| POST | /results/sheet/submit | staff:manage_results | 409 `marks_missing`, `marks_too_high` (`details.count`), `no_students` |
| POST | /results/sheet/publish | perm:manage_results | 409 `not_submitted` |
| POST | /results/sheet/return | perm:manage_results | `reason` (3–500 characters). Submitted or published → draft |
| GET | /results/me | student | `{student, issued_on, cgpa, credits, credits_earned, subjects_to_pass, retakes, terms: [{term_id, term_name, faculty_name, semester, gpa, credits, credits_earned, unpublished_subjects, subjects: [{…, retake, counted}]}]}`, newest first, published only. `counted` = the attempt in the CGPA; `retakes` = registered, not published yet |
| GET | /results/students/{student_id} | admin | The same for any student |
| GET | /results/retakes | admin | `faculty_id`, `registered`, `search`, `skip`, `limit` (1–200). `{total, items: [{student_id, student_number, name, subject_id, subject_name, subject_code, letter, term_name, retake \| null}]}`: subjects failed and not passed since |
| GET | /results/retakes/classes | admin | `subject_id`. Classes it can be retaken with |
| POST | /results/retakes | perm:manage_results | `{student_id, …class}` → `{id}`. 409 `retake_not_needed`, `already_in_class`, `sheet_locked`, `already_registered`; 404 `class_not_found` |
| DELETE | /results/retakes/{retake_id} | perm:manage_results | 409 `has_marks` |
| GET, PUT | /results/grading-rules | staff, perm:manage_results | `{internal_max, final_max, part_pass_percentage, scale: [{letter, min_percentage, points}]}`. 422 when the scale makes no sense |

### 2.4c Exams — `routes/exams.py` — `api.exams`
Rules: domain-rules.md §10b. Times are `HH:MM:SS`.

| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /exams/classes | admin | `term_id` (default: the timetable in use), `faculty_id`, `semester`, `status` (`not_scheduled`, `draft`, `published`), `skip`, `limit` (1–200). `{term_id, terms: [{id, name, exam_start, exam_end}], counts: {status: n}, total, classes: [{…class, names, exam_id, exam_date, start_time, end_time, status, rooms}]}`, by date, unscheduled last. `counts` ignores `status` |
| PUT | /exams | perm:manage_exams | `{…class, exam_date, start_time, end_time, rooms: [{room_id, invigilator_id?}]}` → `{id}`. Schedules or changes the exam and seats the students. 400 `invalid_time`, `outside_exam_period`, `in_the_past`, `invalid_rooms`; 404 `class_not_found`; 409 `no_exam_period`, `holiday`, `class_busy`, `room_off`, `invigilator_busy`, `not_enough_seats` (`details.students`, `details.seats`), `exam_over` |
| POST | /exams/publish | perm:manage_exams | `{term_id, faculty_id?, semester?}` → `{published}`. 409 `nothing_to_publish` |
| GET | /exams/{exam_id} | staff | `{…class, names, exam_date, start_time, end_time, status, rooms: [{room_id, name, capacity, invigilator_id, invigilator_name}], term_started, can_edit, can_decide, minimum_percentage, students: [{student_id, student_number, name, retake, room_id, room, seat_no, clash, allowed, basis, reason, percentage}]}`. `basis`: `decision`, `retake`, `attendance`, `no_attendance`. For an invigilator: their room only, with `basis`, `reason` and `percentage` null. Teachers get 404 for drafts and other classes |
| DELETE | /exams/{exam_id} | perm:manage_exams | With its seats and decisions. 409 `exam_over` |
| POST | /exams/{exam_id}/seats | perm:manage_exams | Seat students who joined later. 409 `no_rooms`, `not_enough_seats`, `exam_over` |
| PUT | /exams/{exam_id}/students/{student_id} | perm:manage_exams | `{allowed: bool \| null, reason?}`; null goes back to the rule. 400 `reason_required` |
| GET | /exams/rooms | admin | All rooms: `[{id, name, capacity, is_active, free}]`. With `exam_date`, `start_time`, `end_time` (and `exam_id` to leave out), `free` excludes seats other exams use then |
| POST, PUT, DELETE | /exams/rooms, /exams/rooms/{room_id} | perm:manage_exams | `{name, capacity (1–2000), is_active}`. 409 `room_exists`, `seats_in_use`, `room_in_use` |
| GET | /exams/me | student | `{student, minimum_percentage, exams: [{id, names, semester, term_name, exam_date, start_time, end_time, retake, room, seat_no, allowed, basis, reason, percentage}]}`: published exams of the current (else last) term |
| GET | /exams/teaching | staff | Published exams of the teacher's classes and those they invigilate: `[{…, teaches, watches_room}]` |

### 2.4d Leave — `routes/leave.py` — `api.leave`
Rules: domain-rules.md §5b. A request is `{id, leave_type, start_date, end_date, days, reason, status, requested_at, decided_at, decision_note, cancelled_at, cancellation_reason}`.

| Method | Path | Guard | Purpose |
|---|---|---|---|
| POST | /leave | student or teacher | `{leave_type, start_date, end_date, reason (≤ 1000)}` → `{id, status}`. 422 `invalid_dates`, `too_long`, `too_late`, `too_early`; 409 `overlapping_leave` |
| GET | /leave/me | student or teacher | `skip`, `limit` (≤ 100) → `{total, earliest_start, latest_start, max_days, requests: [{…, can_withdraw}]}`; for teachers also `balance: [{leave_type, allowed (null = no limit), used}]` of this year |
| POST | /leave/{leave_id}/withdraw | the person | 409 `not_open`, `leave_started`; 404 for someone else's |
| GET | /leave | perm:manage_leave | `status`, `role` (`student`, `teacher`, `staff` = recorded for somebody without an account), `search` (name or ID), `skip`, `limit` (≤ 200) → `{total, pending, requests: [{…, role, name, code, semester, faculty_name}]}` |
| GET | /leave/{leave_id} | perm:manage_leave | Adds `decided_by`, `cancelled_by`, `other_requests` (last 5) and, for students, `absences` and `excused` (records on those days); for teachers, `class_count` and `classes` (first 100); for teachers and staff, `working_days`, `unpaid_days` and `balance` (without this request) |
| POST | /leave/{leave_id}/decision | perm:manage_leave | `{approve, note?}` → `{id, status, records_changed}`. 409 `not_pending`, 422 `reason_required` (rejecting without a note) |
| POST | /leave/{leave_id}/cancel | perm:manage_leave | `{reason}` → `{id, status, records_changed}`. 409 `not_approved` |

### 2.4e Course materials — `routes/materials.py` — `api.materials`
Rules: domain-rules.md §11. A class is `term_id, faculty_id, semester, subject_id`. A material is `{id, title, description, url, file_name, size_bytes, created_at, created_by}`: a link has `url`, a file has `file_name` and `size_bytes`.

| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /materials/classes | staff | `term_id` (default: current, else last), `faculty_id`, `semester`, `skip`, `limit` (1–200). `{term_id, terms, total, classes: [{…class, names, materials: n, teachers}]}`; teachers get their own |
| GET | /materials | staff (class) | The class in the query. `{…class, names, can_edit, visible_from, file_types, max_file_size, materials}`. 403 `not_your_class`, 404 `class_not_found` |
| POST | /materials | teacher of the class or perm:manage_academics | Multipart form: the class, `title`, `description?` and `file`, or `url` → `{id}`. 409 `term_closed`, `too_many_materials`; 413 `file_too_large`; 422 `file_type_not_allowed`, `empty_file`, `invalid_title`, `invalid_link` |
| PUT | /materials/{material_id} | same | `{title, description, url}` (`url` only for a link) |
| DELETE | /materials/{material_id} | same | Deletes the file too |
| GET | /materials/me | student | `term_id` (default: the newest with a class). `{term_id, terms, subjects: [{…class, subject_name, subject_code, retake, materials}]}` |
| GET | /materials/{material_id}/file | the class's students, its teachers, admins | The file as a download. 404 `material_not_found` (also for other students), `file_missing`; 409 `not_a_file` |

### 2.4f Assignments — `routes/assignments.py` — `api.assignments`
Rules: domain-rules.md §12. An assignment is `{id, title, instructions, due_at, is_past_due, allow_late, max_marks, file_name, size_bytes}`. Times are returned in campus time with its offset; `due_at` is sent as `YYYY-MM-DDTHH:MM` (campus time). A mark is `{marks, feedback, marked_at}`, a submission `{submitted_at, late, text, files: [{id, file_name, size_bytes}]}`. "Class staff" are its teachers and admins with `manage_academics`.

| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /assignments/classes | staff | Like `/materials/classes`, with `assignments: n` |
| GET | /assignments | staff (class) | The class in the query. `{…class, names, can_edit, visible_from, file_types, max_file_size, term_start, term_end, students, assignments: [{…assignment, handed_in, marked, to_mark}]}` |
| POST | /assignments | class staff | Multipart form: the class, `title`, `instructions?`, `due_at`, `allow_late`, `max_marks?`, `file?` → `{id}`. 409 `term_closed`, `too_many_assignments`; 413 `file_too_large`; 422 `due_in_the_past`, `due_outside_term`, `invalid_title`, `invalid_max_marks`, `file_type_not_allowed`, `empty_file` |
| PUT | /assignments/{assignment_id} | class staff | `{title, instructions, due_at, allow_late, max_marks}`; the file can't be replaced. 409 `already_marked` |
| DELETE | /assignments/{assignment_id} | class staff | 409 `has_submissions` |
| GET | /assignments/{assignment_id}/submissions | staff (class) | The class, `assignment` and `students: [{student_id, student_number, name, submitted_at, late, files: n, mark}]` |
| GET | /assignments/{assignment_id}/submissions/{student_id} | staff (class) | `{submission, mark}`, each may be `null` |
| PUT | /assignments/{assignment_id}/submissions/{student_id}/mark | class staff | `{marks, feedback, seen_submitted_at}` (the `submitted_at` on screen). 409 `submission_changed`, `term_not_started`; 422 `invalid_marks`; 404 `student_not_in_class` |
| DELETE | same | class staff | Take the mark back. 404 `not_marked` |
| GET | /assignments/me | student | `term_id` (default: the newest with a class). `{term_id, terms, file_types, max_file_size, max_files, subjects: [{…class, subject_name, subject_code, retake, assignments: [{…assignment, submission, mark, can_hand_in, closed_reason}]}]}` |
| POST | /assignments/{assignment_id}/submission | student of the class | Multipart form: `text`, `files` (repeated), `keep` (repeated: ids of earlier files to keep). Replaces earlier work. Refused with `too_late`, `already_marked`, `term_not_started`, `term_closed`, `nothing_to_hand_in`, `too_many_files`, `file_too_large`, `text_too_long` |
| GET | /assignments/{assignment_id}/file | the class's students and staff | The task's file as a download. 404 `assignment_not_found`, `no_file`, `file_missing` |
| GET | /assignments/files/{file_id} | the student who handed it in, class staff | A handed-in file. 404 `file_not_found` (also for other students), `file_missing` |

### 2.4g Fees — `routes/fees.py` — `api.fees`
Rules: domain-rules.md §13. "Admin" means perm:manage_fees, for reading too. Amounts are rupees with at most 2 decimals. A payment is `{id, receipt_no, amount, method, reference, paid_on, cancelled, cancel_reason}`.

| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /fees | admin | `term_id` (default: the timetable in use), `faculty_id`, `semester`, `skip`, `limit` (≤ 100). `{term_id, terms, total, starts_on, fees: [{id, faculty_id, faculty_name, semester, name, amount, due_on, charged, to_charge}]}`; `starts_on` is set and `to_charge` is `null` before the term starts |
| POST | /fees | admin | `{term_id, faculty_ids, semesters, name, amount, due_on}` → `{added}`. 409 `fee_exists`; 422 `invalid_due_date`, `no_such_class` |
| PUT | /fees/{fee_id} | admin | `{name, amount, due_on}`. 409 `fee_charged` (name or amount), `fee_exists` |
| DELETE | /fees/{fee_id} | admin | 409 `fee_charged` |
| POST | /fees/{fee_id}/charge | admin | Charge those in the class who aren't yet → `{charged}`. 409 `term_not_started` |
| POST | /fees/{fee_id}/undo | admin | `{reason}` → `{cancelled}`. 409 `not_charged` |
| GET | /fees/students | admin | `status` (`owing`, `overdue`, `credit`; none = everyone), `faculty_id`, `semester`, `search`, `skip`, `limit` (≤ 200). `{total, owed, overdue, students: [{id, student_number, name, semester, faculty_name, is_studying, balance, overdue}]}`; the sums are for everyone the filters match |
| GET | /fees/students/{student_id} | admin | `{today, student, charged, discounts, paid, balance, overdue, next_due: {due_on, amount}\|null, charges: [{id, description, amount, due_on, open, is_overdue, added_on, added_by, can_cancel, cancelled, cancel_reason, cancelled_by}], payments: [{…payment, received_by, cancelled_by}]}`. A discount has a negative `amount`; `open` is what is still to pay |
| POST | /fees/students/{student_id}/charges | admin | `{kind: charge\|discount, description, amount, due_on?, allow_credit?}` → `{id}`. 409 `more_than_owed` (discount, unless `allow_credit`); 422 `due_date_required`, `invalid_due_date` |
| POST | /fees/charges/{charge_id}/cancel | admin | `{reason}`. 409 `class_fee`, `already_cancelled` |
| POST | /fees/students/{student_id}/payments | admin | `{amount, method, reference?, paid_on, request_id, allow_credit?}` → `{id, receipt_no}`. `request_id` is a UUID made once per form; the same one returns the same payment. 409 `more_than_owed` (details `balance`), `already_recorded`; 422 `paid_in_future` |
| GET | /fees/payments | admin | `from`, `to` (default today), `method`, `search` (name, ID or exact receipt number), `skip`, `limit` (≤ 200). `{from, to, total, amount, by_method, payments: [{…payment, student_id, student_number, name}]}`; the sums leave out cancelled ones |
| GET | /fees/payments/{payment_id} | admin | The receipt: `{…payment, received_by, student}` |
| POST | /fees/payments/{payment_id}/cancel | admin | `{reason}`. 409 `already_cancelled` |
| GET | /fees/me | student | Own account, without the staff names and cancelled charges |
| GET | /fees/me/payments/{payment_id} | student | Own receipt. 404 `payment_not_found` for another's |

### 2.4h Guardians — `routes/guardians.py` — `api.guardians` (office, student), `api.guardian` (portal)
Rules: domain-rules.md §14. A guardian of a student is `{id, full_name, email, relation, added_at}`; `id` is the link's. `relation`: `father`, `mother`, `spouse`, `guardian`, `other`.

| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /guardians/students/{student_id} | admin | The student's guardians |
| POST | /guardians/students/{student_id} | perm:manage_students | `{full_name, email, relation, use_existing?}` → `{id, setup_url, link_expires_at}`; `setup_url` is shown once and `null` when the guardian has an account. 409 `guardian_exists` (details `full_name`, `students`; send `use_existing: true` to confirm), `already_linked`, `email_in_use`, `student_removed` |
| POST | /guardians/{link_id}/setup-link | perm:manage_students | New link to choose a password → `{setup_url, link_expires_at}`; earlier ones stop working |
| DELETE | /guardians/{link_id} | perm:manage_students | Without a student left, the account is switched off |
| GET | /guardians/me | student | Who can see the caller's records |
| GET | /guardian/students | guardian | `[{id, name, student_number, faculty_name, semester, graduated_on, relation, email_updates}]`; `email_updates` is `null` while email is off |
| PUT | /guardian/students/{student_id}/email-updates | guardian | `{on}` → `{email_updates}`: whether the evening email includes this student |
| GET | /guardian/students/{student_id}/attendance | guardian | `{term, term_state, overall, per_subject, eligibility, policy}` of the metrics block (§3.7), for the current or last term. This and the paths below: 404 `student_not_found` for a student who isn't theirs |
| GET | /guardian/students/{student_id}/attendance/records | guardian | `status`, `skip`, `limit` (≤ 100). Held classes, newest first: `{total, records: [{id, date, start_time, end_time, subject_name, status}]}` |
| GET | /guardian/students/{student_id}/results | guardian | As `GET /results/me` |
| GET | /guardian/students/{student_id}/fees | guardian | As `GET /fees/me` |
| GET | /guardian/students/{student_id}/fees/payments/{payment_id} | guardian | As `GET /fees/me/payments/{payment_id}` |

### 2.4i Admissions — `routes/admissions.py` — `api.admissions`
Rules: domain-rules.md §15. `status`: `submitted`, `waitlisted`, `accepted`, `rejected`, `withdrawn`, `enrolled`.

| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /admissions/open | public | Rounds open today with their faculties: `{rounds, next, file_types, max_files, max_file_size}`; `next` is the next round to open |
| POST | /admissions/apply | public | Multipart: `application` (JSON: `round_id`, `faculty_id`, `full_name`, `email`, `phone_number`, `date_of_birth`, `address`, `guardian_name`, `guardian_phone`, `school`, `qualification`, `grade`, `completed_year`, `agreed: true`), `photo`, `files` (1 to 4) → `{reference, emailed}`. 409 `applications_closed`, `already_applied`; 422 `files_required`, `too_many_files`, `file_type_not_allowed`, `file_unreadable`, `photo_unreadable`, `photo_unclear`, `invalid_date_of_birth`, `invalid_year`; 413 `file_too_large`; 429 `too_many_requests`; 503 without the face engine |
| POST | /admissions/status | public | `{reference, email}` → the applicant's own application. 404 `application_not_found`, 429 after too many wrong tries |
| POST | /admissions/withdraw | public | `{reference, email}`. 409 `cannot_withdraw` |
| GET | /admissions/rounds | perm:manage_admissions | Newest first (`skip`, `limit` ≤ 100), with `state`, `faculties` (`seats`, `taken`) and `counts` per status |
| POST, PUT | /admissions/rounds, /admissions/rounds/{round_id} | perm:manage_admissions | `{name, opens_on, closes_on, starts_on, instructions?, faculties: [{faculty_id, seats?}]}` → `{id}`. 409 `round_exists`, `faculty_has_applications`; 422 `invalid_dates`, `unknown_faculty` |
| DELETE | /admissions/rounds/{round_id} | perm:manage_admissions | 409 `round_has_applications` |
| GET | /admissions/applications | perm:manage_admissions | `round_id`, optional `faculty_id`, `status`, `search`, `skip`, `limit` (≤ 200). Oldest first: `{total, applications}` |
| GET | /admissions/applications/{application_id} | perm:manage_admissions | Everything about one, with its files, seats, `email_in_use` and `emails_applicant` (email is on) |
| GET | /admissions/applications/{application_id}/photo, /admissions/files/{file_id} | perm:manage_admissions | The photo (JPEG); one document as a download |
| POST | /admissions/applications/{application_id}/decision | perm:manage_admissions | `{decision, note?, over_seats?}`. 409 `no_seats_left` (details `seats`, `taken`; send `over_seats: true` to confirm), `not_open`; 422 `note_required` |
| POST | /admissions/applications/{application_id}/enroll | perm:manage_admissions | Makes the student → `{student_id, student_number, full_name, email, faculty_name, setup_url, link_expires_at}`; `setup_url` is shown once. 409 `not_accepted`, `email_in_use`, `students_changed`; 422 `photo_unclear` |

### 2.4j Library — `routes/library.py` — `api.library`
Rules: domain-rules.md §16. "Office" means perm:manage_library, for reading too. A loan is `{id, book_id, title, authors, number, lent_on, due_on, closed_on, outcome, renewals, days_late, fine, can_renew}`; for the office also `note`, `price` and `borrower: {user_id, name, is_student, number, faculty_name, semester, is_here}`.

| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /library/books | any (not guardians) | `search` (title, author, ISBN, exact copy number), `category`, `available`, `skip`, `limit` (≤ 100). `{total, categories, books: [{id, title, authors, isbn, publisher, edition, published_year, category, shelf, price, copies, available}]}` |
| POST | /library/books | office | Those fields plus `count` or `numbers` (≤ 100) for its copies → `{id, numbers}`. 409 `book_exists`, `number_exists`; 422 `invalid_isbn`, `invalid_year`, `number_twice` |
| GET, PUT, DELETE | /library/books/{book_id} | office | The book with `copy_list: [{id, number, status, lent: {to, due_on}\|null}]`; change; delete (409 `book_was_lent`) |
| POST | /library/books/{book_id}/copies | office | Either `count` or `numbers` → `{numbers}`. 409 `number_exists`, `too_many_copies` (500 a book) |
| PUT, DELETE | /library/copies/{copy_id} | office | `{status: held\|lost\|withdrawn}`, 409 `copy_is_lent`; delete, 409 `copy_was_lent` |
| GET | /library/borrowers | office | `search`: up to 10 students and teachers, an exact ID first |
| GET | /library/borrowers/{user_id} | office | The person with `limit` and their open `loans` |
| GET | /library/loans | office | `status` (`open`, `overdue`, `closed`), `search`, `skip`, `limit` (≤ 200) → `{total, open, overdue, loans}` |
| POST | /library/loans | office | `{user_id, number}` → `{id, due_on}`. 409 `copy_is_lent`, `copy_not_held`, `has_overdue`, `limit_reached`, `borrower_left`; 404 `copy_not_found` |
| POST | /library/loans/{loan_id}/renew, /library/me/loans/{loan_id}/renew | office; the borrower | `{due_on}`. 409 `is_overdue`, `no_renewals_left`, `too_early`, `already_closed`, `borrower_left` |
| POST | /library/loans/{loan_id}/lost | office | `{amount, note?}`; 0 charges nothing. 409 `already_closed`; 422 `no_fee_account` (a teacher) |
| POST | /library/returns | office | `{number, fine?: charge\|waive, note?}` → `{title, number, name, days_late, charged}`. 409 `fine_due` (details `name`, `title`, `number`, `days_late`, `fine`; send `fine`), `not_lent`; 422 `note_required` (waive) |
| GET | /library/me | student, teacher | `{limit, days, max_renewals, fine_per_day, loans, history}` (the last 50) |
| GET, PUT | /library/rules | office | `student_books`, `student_days`, `teacher_books`, `teacher_days`, `max_renewals`, `fine_per_day`, `max_fine` (null = no limit) |

### 2.4k Hostels — `routes/hostel.py` — `api.hostel`
Rules: domain-rules.md §17. All but `/hostels/me` need perm:manage_hostel, for reading too. A stay is `{id, hostel_id, hostel_name, room_id, room_number, floor, monthly_fee, moved_in, moved_out, has_begun}`. Refusals are 409 or 422 with `code` and `message`.

| Method | Path | Purpose |
|---|---|---|
| GET | /hostels | `{hostels: [{id, name, residents: women\|men\|everyone, address, warden_name, warden_phone, rooms, beds, taken}]}`; `beds` counts rooms in use |
| POST | /hostels | Those first fields → `{id}`. 409 `hostel_exists` |
| GET, PUT, DELETE | /hostels/{hostel_id} | The hostel with `room_list: [{id, number, floor, beds, monthly_fee, in_use, residents: [{student_id, name, moved_in}]}]`; change; delete (409 `hostel_has_rooms`, `hostel_was_charged`) |
| POST | /hostels/{hostel_id}/rooms | `{numbers (≤ 100), floor?, beds (1–50), monthly_fee?}` → `{added}`. 409 `room_exists`, `too_many_rooms` (500 a hostel); 422 `number_twice` |
| PUT, DELETE | /hostels/rooms/{room_id} | `{number, floor, beds, monthly_fee, in_use}`, 409 `room_exists`, `beds_taken`, `room_has_residents`; delete, 409 `room_was_used` |
| GET | /hostels/students | `search`: up to 10 students with the `place` they have |
| GET | /hostels/stays | `status` (`current`, `past`), `hostel_id`, `search`, `skip`, `limit` (≤ 200) → `{total, stays}`, each with `student: {id, student_number, name, semester, faculty_name, is_studying}` |
| POST | /hostels/stays | `{student_id, room_id, moved_in}` → `{id}`. 409 `student_left`, `has_a_place`, `room_not_in_use`, `room_full`; 422 `invalid_date`, `overlaps` |
| POST | /hostels/stays/{stay_id}/move | `{room_id, on}`. 409 `same_room`, `room_not_in_use`, `room_full`, `already_ended`; 422 `in_future`, `before_moving_in` |
| POST | /hostels/stays/{stay_id}/end | `{on}`. 409 `already_ended`; 422 `in_future`, `before_moving_in` |
| GET | /hostels/bills | `hostel_id`, `skip`, `limit` (≤ 100) → `{total, bills: [{id, hostel_id, hostel_name, month, due_on, students, amount}]}`, without cancelled charges |
| GET | /hostels/bills/preview | `hostel_id`, `month` (its first day) → `{students, amount, due_on}`: what charging would do now. 422 `invalid_month` |
| POST | /hostels/bills | `{hostel_id, month, due_on}` → `{charged}`. 409 `nobody_to_charge`; 422 `invalid_month`, `invalid_due_date` |
| POST | /hostels/bills/{bill_id}/undo | `{reason}` → `{cancelled}` |
| GET | /hostels/me | student: `{place, history}`; `place` is a stay with `address`, `warden_name` and `warden_phone`, or null |

### 2.4l Staff and salaries — `routes/hr.py` — `api.hr`
Rules: domain-rules.md §18. All but `/hr/me*` need perm:manage_hr, for reading too. A contract is `{id, kind: permanent|fixed_term|part_time, job_title, department, starts_on, ends_on, basic_salary, pay_items: [{label, amount}], note, was_paid}`; a deduction is a negative amount. Unknown ids are 404 (`staff_not_found`, `contract_not_found`, `pay_run_not_found`, …).

| Method | Path | Notes |
|---|---|---|
| GET | /hr/me | teacher, admin: `{record}`, one's own record without the contract notes, or null |
| GET | /hr/me/payslips/{payslip_id} | teacher, admin: one's own payslip; 404 for someone else's |
| GET | /hr/staff | `show` (`working`, `ending`, `starting`, `left`, `no_contract`), `search`, `skip`, `limit` (≤ 200) → `{total, staff: [{id, number, name, account, state, job_title, department, starts_on, ends_on}], teachers_without_record}` |
| POST | /hr/staff | `{number, user_id? or full_name?, phone?, home_address?, emergency_contact?, pan_number?, bank_name?, bank_account?}` → `{id}`. 404 `account_not_found`; 409 `number_exists`, `account_used`; 422 `name_or_account` |
| POST | /hr/staff/teachers | A record for each active teacher without one → `{added}` |
| GET | /hr/accounts | `search`: up to 10 teachers and admins without a record |
| GET, PUT, DELETE | /hr/staff/{staff_id} | The record with `contracts`, `contract_id` (the one that counts today), `leave_year`, `balance`, `leave`, `payslips`, `photo_at`; change (409 `number_exists`, 422 `name_needed`); delete (409 `staff_in_use`) |
| GET, PUT | /hr/staff/{staff_id}/photo | JPEG (404 `photo_not_found`); save `{photo}` (base64 or data URL) → `{photo_at}`, 422 `photo_unreadable` |
| POST | /hr/staff/{staff_id}/account | `{user_id}`: connect an account. 409 `has_an_account`, `account_used`, `both_have_leave` |
| POST | /hr/staff/{staff_id}/contracts | A contract → `{id}`. 409 `overlaps`, `was_paid`; 422 `end_needed`, `invalid_dates` |
| PUT, DELETE | /hr/contracts/{contract_id} | Change, delete. 409 `was_paid`, `overlaps` |
| POST | /hr/staff/{staff_id}/leave | `{leave_type, start_date, end_date, reason}`: approved at once → `{id}`. 409 `overlapping_leave`; 422 `invalid_dates`, `too_long` |
| POST | /hr/staff/{staff_id}/leave/{leave_id}/cancel | `{reason}` |
| GET, PUT | /hr/leave-allowance | `{sick, family, official, other}`: paid days a year, null = no limit |
| GET | /hr/salaries | `skip`, `limit` (≤ 100): months, newest first |
| POST | /hr/salaries | `{month}` (its first day) → `{id}`. 409 `month_exists`; 422 `invalid_month` |
| GET | /hr/salaries/{run_id} | `search`, `skip`, `limit` (≤ 200) → `{id, month, status: draft\|final, paid_on, people, without_bank, gross, deductions, net, total, payslips: [{payslip_id, staff_id, number, name, job_title, has_bank, lines, gross, deductions, net}]}`; the sums are of everybody, `total` counts the matches |
| DELETE | /hr/salaries/{run_id} | Delete a draft. 409 `already_finished`, `has_extras` |
| POST | /hr/salaries/{run_id}/extras | `{staff_id, label, amount}` → `{id}`. 409 `already_finished`, `not_in_month` |
| DELETE | /hr/extras/{extra_id} | 409 `already_finished` |
| POST | /hr/salaries/{run_id}/finish | `{net}`, the total on the screen → `{payslips}`. 409 `total_changed` (`details.total`), `negative_pay`, `nobody_to_pay`, `already_finished` |
| POST | /hr/salaries/{run_id}/reopen | 409 `not_finished`, `already_paid` |
| PUT | /hr/salaries/{run_id}/paid | `{paid_on}` or null to take it back. 409 `not_finished`; 422 `invalid_date` |
| GET | /hr/salaries/{run_id}/transfers | Bank accounts and amounts. 409 `not_finished` |
| GET | /hr/payslips/{payslip_id} | One payslip |

### 2.4m University and ID cards — `routes/university.py` — `api.university`, `api.idCards`
Rules: domain-rules.md §19.

| Method | Path | Guard | Notes |
|---|---|---|---|
| GET | /university | public | `{name, address, phone, email, website, card_signer, logo_at}`; empty texts when not set |
| PUT | /university | perm:manage_settings | The words above, without `logo_at` → the same as GET |
| GET | /university/logo | public | PNG; add `?v={logo_at}` so a new one isn't hidden by the cache. 404 `logo_not_found` |
| PUT, DELETE | /university/logo | perm:manage_settings | Form with `file` (≤ 2 MB) → the same as GET. 413 `file_too_large`; 422 `logo_unreadable`, `logo_too_large` (pixels) |
| GET | /id-cards/students | perm:manage_students | `student_id`, or `faculty_id` and `semester`; `skip`, `limit` (≤ 100) → `{issued_on, suggested_until, total, without_photo: {total, people: [{number, name}] (first 20)}, cards: [{id, number, name, title, detail, ends_on, photo (data URL)}]}`. 422 `class_or_student` |
| GET | /id-cards/staff | perm:manage_hr | `staff_id?`, `skip`, `limit` → the same |

### 2.5 Faculties — `routes/faculties.py` — `api.faculties`
| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /faculties/ | **public** | List faculties, with `duration_semesters` |
| POST | /faculties/ | admin | Create faculty |
| GET | /faculties/{faculty_id}/cascade-preview | admin | What a delete would remove or block |
| PATCH | /faculties/{faculty_id} | admin (`manage_academics`) | `{duration_semesters}` (1–8) |
| DELETE | /faculties/{faculty_id} | admin | 409 if students, attendance, result sheets, events or targeted notifications reference it. `?force=true` also removes unused subjects and schedules |

### 2.6 Subjects and legacy classes — `routes/subjects.py`, `routes/classes.py` — `api.subjects`, `api.classes`
| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /subjects/ | auth | Subjects, optional `faculty_id`,`semester` |
| GET | /subjects/by-faculty-semester | auth | Required `faculty_id`, optional `semester` |
| GET | /subjects/by-faculty | auth | Required `faculty_id` |
| POST | /subjects/ | admin | Create subject |
| GET | /subjects/{subject_id} | auth | One subject |
| DELETE | /subjects/{subject_id} | admin | Delete subject |
| GET | /subjects/debug-auth, /subjects/debug-test | debug | Bearer-auth sanity checks |
| GET | /classes | auth | DEPRECATED: subjects shown as "classes" (`skip`,`limit`) |
| GET | /classes/{class_id} | auth | DEPRECATED: one subject as a class |
| POST/PUT/DELETE | /classes, /classes/{class_id} | admin+ | DEPRECATED: create/update/delete a subject through the classes view |

### 2.7 Schedules (timetable) — `routes/schedules.py` — `api.schedules`
| Method | Path | Guard | Purpose |
|---|---|---|---|
| POST | /schedules | admin+ | Create timetable row in `term_id` (default: the timetable in use; `academic_year` defaults to the term's). Cohort, classroom or teacher overlap in that term → 409; ended term or no term → 400 |
| POST | /schedules/copy | admin+ | Copy a term's active rows: `{from_term_id, to_term_id, faculty_id?, semester?, include_teachers=true}` → `{from_term_id, to_term_id, found, copied, copied_without_teacher, skipped, skipped_slots: [{schedule_id, clash: class\|classroom\|teacher}]}` (at most 50 listed). Same term or ended target → 400 |
| GET | /schedules | auth | One term's rows: `term_id`, default the timetable in use. Each row has `term_id`, `term_name`. Filters `faculty_id, semester, academic_year, day_of_week, is_active, skip, limit` (paging only when `limit` is set) |
| GET | /schedules/today | auth | Today's sessions (optional cohort). `?envelope=true` → `{date, term_state, day_status, day_status_detail, items}` |
| GET | /schedules/student/today | student | Today's sessions for the student's cohort with `my_status` + check-in window (§3.2) |
| PUT | /schedules/{schedule_id} | admin+ | Update row (re-validated); its term can't change. Edits apply from the next materialized day |
| DELETE | /schedules/{schedule_id} | admin+ | Hard delete only without history, otherwise deactivates |
| POST | /schedules/{schedule_id}/toggle | admin+ | Toggle `is_active`. Re-activation that overlaps → 409 |

### 2.8 Attendance and sessions — `routes/attendance.py` — `api.attendance`, `api.attendanceAdmin`, `api.sessions`, `api.records`
| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /attendance | auth→scoped | Record list. Filters `student_id, subject_id, faculty_id, semester, status, date, start_date, end_date, search, skip, limit` → `{records, total, skip, limit, hasMore}`, newest first. Students: own only. Teachers: own cohorts. With no filters at all, `total` is the planner's row estimate once the table holds 100,000+ rows |
| GET | /attendance/summary | auth+scope | Metrics summary (`student_id?, start_date?, end_date?` as of, `term_id?`). No `student_id` gives an aggregate (admin: everyone; teacher: own cohorts) |
| GET | /attendance/student-subject-breakdown/{student_id} | auth+scope | Per-subject term-to-date metrics. `month`/`year` only move the as-of date |
| GET | /attendance/calendar | auth→student | Own month calendar (`year`,`month` required) |
| GET | /attendance/students-by-subject | staff | Register-style roster for `faculty_id, semester, subject_id` (+`date, session_id, start_time`). Teacher must teach that class. `attendance_status: null` when unmarked; legacy `status: "no_data"` |
| GET | /attendance/sessions/unrecorded | staff | Unrecorded or review-flagged sessions, paginated (§3.4) |
| GET | /attendance/sessions | staff | Sessions on `date` (default today) + filters `faculty_id, semester, subject_id` → `{date, sessions, total}`. Teacher: own only |
| POST | /attendance/sessions/makeup | staff | Create a make-up session (§3.4) |
| GET | /attendance/sessions/{session_id}/register | staff (owner) | Session + roster with records |
| POST | /attendance/sessions/{session_id}/register | staff (owner) | Register submission (`submit=True`) |
| POST | /attendance/sessions/{session_id}/cancel | staff (owner) | Cancel (`{reason}` required). Records kept, excluded from metrics |
| POST | /attendance/sessions/{session_id}/uncancel | staff (owner) | Restore (`{reason}`) |
| POST | /attendance/sessions/{session_id}/clear-review | admin | Clear `review_required` (`{reason}`) |
| GET | /attendance/sessions/{session_id}/presence-code | staff (owner) | Current rotating check-in code + QR deep link (§3.11). 403 `not_session_teacher`, 404 `session_not_found`, 409 `not_today` / `session_cancelled` |
| GET | /attendance/sessions/{session_id}/checkin-count | staff (owner) | Live count `{session_id, roster_size, checked_in, late, on_leave}`; `checked_in` = present or late (§3.11) |
| GET | /attendance/sessions/{session_id}/face-attempts | staff (owner) | Face check-in attempts, newest first (max 200), with a summary over all attempts (§3.11) |
| PATCH | /attendance/records/{record_id}/metrics-exclusion | admin | `{excluded, reason}`, audited |
| GET | /attendance/records/{record_id}/audit | staff | Audit trail (teacher: own sessions only) |
| POST | /attendance | admin | Single-record write (not a submission). `confirm_held` (§3.6) |
| POST | /attendance/mark-bulk | admin | Register submission for one resolved session (§3.5) |
| POST | /attendance/auto-absent | admin | DEPRECATED alias of `POST /auto-absent/trigger` (`?target_date=`). Errors use the structured shape (422 `invalid_target_date`) |
| GET | /attendance/auto-absent/stats | admin | Auto vs manual absent counts for `target_date` (default today) |
| GET | /attendance/{attendance_id} | auth+scope | One record. Keep this route last: it is a catch-all path parameter |

### 2.9 Teacher portal — `routes/teacher_dashboard.py` (prefix `/teacher`) — `api.teacher`
All routes need a teacher profile (`teacher`). Admins cannot use them.

| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /teacher/dashboard | teacher | Profile, `stats` (incl. `unrecorded_sessions`), `subjects`, `today_schedule[]` (each item has `session_id, session_status, kind, recorded_count, roster_size, submitted_at, is_cancelled`), `term_state`, `term` |
| GET | /teacher/schedule | teacher | Own timetable in use (`day_of_week?`) |
| GET | /teacher/subjects/{subject_id}/students | teacher | Today's roster of each cohort the teacher teaches the subject to (`semester` required, `faculty_id?`) |
| GET | /teacher/subjects/{subject_id}/students-with-attendance | teacher | The register of one session (§3.3) |
| GET | /teacher/subjects/{subject_id}/attendance | teacher | Records for the subject in own cohorts (`start_date?, end_date?`) |
| GET | /teacher/subjects/{subject_id}/analytics | teacher | Cohort-subject metrics (`semester` required, `faculty_id?, term_id?`) |
| POST | /teacher/attendance/mark | teacher | Single student write (`confirm_held` supported) |
| POST | /teacher/attendance/bulk-mark | teacher | Register submission (§3.3) |
| GET | /teacher/attendance/my-classes | teacher | Subject+semester+faculty combinations taught |
| GET | /teacher/calendar | teacher | Events for own subjects (`start_date`,`end_date` required) |
| POST | /teacher/notifications/send | teacher | Notify the students of one of own subject/semester classes |
| POST | /teacher/classes/cancel | teacher | Cancel own session: `session_id`, or `schedule_id`+`date`; `reason`; `notify_students` (default true). Wrong weekday/holiday → 422 `not_expected` |
| POST | /teacher/classes/uncancel | teacher | Restore: `session_id`, or `subject_id`+`date` (+`schedule_id/faculty_id/semester/start_time`); `reason` required |
| GET | /teacher/notifications | teacher | Notifications sent by or relevant to the teacher (`skip`,`limit`) |
| GET | /teacher/notifications/inbox | teacher | Inbox (`only_unread, skip, limit`) |
| POST | /teacher/notifications/{notification_id}/read | teacher | Mark read (idempotent) |
| POST | /teacher/notifications/{notification_id}/clear | teacher | Dismiss one |
| POST | /teacher/notifications/clear | teacher | Dismiss all |

### 2.10 Student attendance — `routes/student_attendance.py`, `routes/student_calendar.py` — `api.studentAttendance`, `api.attendance` (calendar)
`/student-attendance/*` reads the caller's own `students` row and returns 404 "Student record not found" for non-students.

| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /student-attendance/summary | auth→own student | Term metrics block + planned/held session context (`term_id?`) |
| GET | /student-attendance/records | auth→own student | History incl. non-counted records (`start_date, end_date, subject_id, status, limit, offset`) |
| GET | /student-attendance/subject-breakdown | auth→own student | Per-subject metrics + cohort subjects without data. Bare list by default; `?envelope=true` → `{subjects, total_subjects, ...metric fields}` |
| GET | /student-attendance/analytics | auth→own student | Period analytics (`period`, `term_id?`), countable sessions only |
| GET | /student-attendance/goals | auth→own student | Sessions needed to reach each target by term end |
| GET | /student-calendar/me | auth→own student | Month calendar (`year`,`month` required, `term_id?`) |
| GET | /student-calendar/{student_id} | auth+scope | Daily statuses, month stats, subject breakdown, term streaks |
| GET | /student-calendar/{student_id}/summary | auth+scope | Term (default) or `start_date..end_date` summary |

### 2.11 Face recognition — `routes/face_recognition.py`, `routes/face_enrollment.py` — `api.faceRecognition`
The rules are in [face-verification.md](face-verification.md). Model work always runs in a worker thread (`aprocess_frames`).

| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /face-recognition/policy | auth | Public face policy subset (what the UI must collect), plus `on_campus_network` (`null` when the campus network check is off) |
| POST | /face-recognition/challenge | student | Single-use liveness challenge `{purpose: checkin|enrolment, session_id?, subject_id?, schedule_id?}` → §6 payload. 400 `invalid_purpose`, 409 `no_registered_face` (check-in), 404 `session_not_found` |
| POST | /face-recognition/mark-attendance | student | Self check-in with frames + challenge + presence code (§3.1) |
| GET | /face-recognition/checkin-progress | student | Place of the own running check-in in the line for the engine: `{state: idle\|waiting\|checking, ahead, estimated_seconds (or null)}` |
| POST | /face-recognition/test | student | Try the own face registration: `{frames[], challenge_id}` (a `checkin` challenge). Same camera checks as a check-in, no class, code or attendance. Always 200: `{passed, message, code, quality_issues, retry_after_seconds}`; codes as in §3.1 (`no_registered_face`, `too_many_attempts`, `challenge_*`, `face_mismatch`, …) |
| POST | /face-recognition/verify-identity | student | Legacy identity check (1..frames_max frames, most frontal matched). `{matched, confidence_score (0.0 unless matched), message, code, quality_issues, retry_after_seconds}`; 400 `no_registered_face`. Logged and rate-limited like check-in |
| GET | /face-recognition/enrollment | student | Own enrolment state `{status, can_enroll, registered_at, model, template_count, consent_at, message}` |
| POST | /face-recognition/register-face-multi | student | Enrol `{images[], consent, challenge_id?}` (§3.12) |
| POST | /face-recognition/register-face | student | Same as `register-face-multi`; also accepts legacy `image_data` (string or list) |
| DELETE | /face-recognition/my-face | student | Delete own templates; status `deleted` (re-enrolling then needs an admin reset). Idempotent |
| GET | /face-recognition/my-attendance | student | Own records (legacy `AttendanceRecord` schema list, newest first). `marked_by` is the marking user's id as a string, or `null` for automatic absences; `status` is any record status (`present`, `late`, `absent`, `excused`, `cancelled`). |
| POST | /face-recognition/verify-face | auth | Quality feedback for one image `{valid, faces_detected, message, feedback, face?, quality_issues}` |
| POST | /face-recognition/detect-faces | auth | Real-time detection feedback `{success, message, faces_detected, faces, feedback, ready_for_capture, quality_issues}` |
| POST | /face-recognition/live-recognition | staff | 1:N identify (active students only, threshold = `match_threshold`). Bands relative to the threshold: excellent ≥ +0.25, good ≥ +0.10, else fair |
| GET | /face-recognition/service-status | **public** | `{status, message, service, model_id, liveness_available, models, policy}` |

`/detect-glasses` was removed (the model never supported it); the debug `face-testing` router is gone.

### 2.12 Calendar and events — `api/calendar.py`, `routes/event_sessions.py` — used directly in `frontend/src/pages/AcademicCalendar.tsx`
Event types: `class, holiday, exam, special_event, cancelled_class`. `holiday`, `exam` (when exams
suspend classes) and `cancelled_class` events **reconcile class sessions in the same transaction**:
sessions they cover are cancelled, and sessions that already have records are flagged
`review_required`. Responses then include `session_impact: {cancelled, review_required, restored,
reassigned, review_cleared, cancelled_session_ids, review_session_ids}`.

| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /calendar/events | auth→role-filtered | Events overlapping `start_date..end_date` (both required), `event_type?` |
| GET | /calendar/month/{year}/{month} | auth | Month view |
| POST | /calendar/events | admin | Create (`title, event_type, start_date, end_date?, start_time?, end_time?, is_all_day, holiday_type?, subject_id?, faculty_id?, color_code "#RRGGBB", ...`) |
| PUT | /calendar/events/{event_id} | admin | Update. Changes to date, scope, type or active re-reconcile sessions |
| DELETE | /calendar/events/{event_id} | admin | Soft delete (`is_active=false`), restores sessions the event cancelled |
| GET | /calendar/events/{event_id}/attendance | admin | Event attendance (legacy event attendance, not class attendance) |
| POST | /calendar/events/{event_id}/attendance | auth→student self/admin | Mark event attendance |
| GET/PUT/POST | /calendar/settings | auth | The user's own calendar settings; the calendar page uses `default_view` (`month`/`week`/`day`) and `start_week_on` (`sunday` by default, or `monday`). POST = upsert alias |
| GET | /calendar/stats/overview | auth | Calendar overview counts for today and this month. `upcoming_events`: on now or starting in the next 30 days. `classes_today`: today's class sessions in the whole school that aren't cancelled; `total_attendance_marked`: how many of them have attendance taken |
| POST | /event-sessions/events/{event_id}/sessions | staff | Add a sub-session to an event |
| GET | /event-sessions/events/{event_id}/sessions | auth | List an event's sub-sessions |
| GET | /event-sessions/events/{event_id}/with-sessions | auth | Event + sub-sessions. Dates are ISO strings (`2027-02-01`), times `HH:MM:SS`, `event_type` is the lowercase value (`special_event`). |
| PUT | /event-sessions/sessions/{session_id} | staff | Update event sub-session |
| DELETE | /event-sessions/sessions/{session_id} | staff | Deactivate event sub-session |
| POST/GET | /event-sessions/sessions/{session_id}/attendance | staff | Mark / list event sub-session attendance |
| GET | /event-sessions/students/{student_id}/session-attendance | auth+scope | A student's event-session attendance (`event_id?`) |

Event sub-sessions (`event_sessions`) are not class sessions (`class_sessions`).

### 2.13 Semester config (terms) — `routes/admin_semester_config.py` — `api.semesterConfig` / `api.semesterConfiguration`
`semester_configurations` is the single source of truth for terms. See §3.8.

| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /admin/semester-config/ | admin | All terms, newest first (`active_only?`), with computed `is_current`, `state`, plus `timetable_slots` (active rows) and `timetable_in_use` |
| GET | /admin/semester-config/current | admin | Term containing today, else 404 `{detail, term_state}` |
| GET | /admin/semester-config/readiness | admin | What is missing before classes stop: `{items: [{issue, term, days}]}`, empty when nothing is. `no_timetable`: `term` has no classes, `days` until it starts. `faculties_without_timetable`: the same when only some faculties with students have classes; adds `faculty_count` and up to 3 `faculty_names`. `no_term`: nothing follows `term`, `days` until it ends; both null if there was never a term. `days` is negative once past |
| GET | /admin/semester-config/validate/dates | admin | Advisory check (`start_date, end_date, exclude_id?`) |
| GET | /admin/semester-config/{config_id} | admin | One term |
| POST | /admin/semester-config/ | admin | Create (201) |
| PUT | /admin/semester-config/{config_id} | admin | Partial update, re-validated |
| DELETE | /admin/semester-config/{config_id} | admin | Deactivate (204). Never a hard delete; `soft_delete` is ignored |
| POST | /admin/semester-config/{config_id}/set-current | admin | **410**: the current term is decided by its dates |

### 2.14 Academic calendar config — DEPRECATED — `routes/admin_calendar_config.py`
Month/day overrides no longer resolve terms. Writes return **410** `{"detail": "Academic periods are managed in Semester Setup"}`.

| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /admin/academic-calendar/current | **public** | Informational month/day boundaries |
| GET | /admin/academic-calendar/defaults | **public** | Legacy defaults (informational) |
| GET | /admin/academic-calendar/overrides | admin | Override history (`include_inactive?`) |
| POST | /admin/academic-calendar/override | admin | **410** |
| DELETE | /admin/academic-calendar/override/{override_id} | admin | **410** |

### 2.15 Calendar generator — RETIRED — `routes/calendar_generator.py`
Class sessions come from the timetable, so CLASS events are no longer generated.

| Method | Path | Guard | Purpose |
|---|---|---|---|
| POST | /calendar-generator/auto-generate | admin | **410** |
| POST | /calendar-generator/generate-semester | admin | **410** |
| POST | /calendar-generator/cleanup-old-events | admin | **410** (events are never hard-deleted) |
| POST | /calendar-generator/regenerate-date-range | admin | **410** |
| GET | /calendar-generator/status | auth | `{status: "disabled", message, term_state, semester}` |

### 2.16 Auto-absent — `routes/auto_absent_trigger.py` — `api.autoAbsent`
| Method | Path | Guard | Purpose |
|---|---|---|---|
| POST | /auto-absent/trigger | admin+ | Run materialization + finalization now (§3.10) |
| GET | /auto-absent/status | admin+ | `auto_absent_service.get_status()` verbatim |
| GET | /auto-absent/runs | admin+ | `job_runs` history (`limit` 1-200, default 20) |

### 2.17 System settings and policy — `routes/system_settings.py` (prefix `/system-settings`) — `api.attendancePolicy`, `api.systemSettings`
Thresholds are contiguous half-open bands over 0-100. The lowest starts at 0, and the
at-risk/critical boundary equals `attendance_minimum`. Writes that break this → 400 `{detail: message}`.

| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /system-settings/attendance-policy | auth | Effective policy + bands + term state (§3.9). The client caches it (`api.attendancePolicy.get`, `.invalidate()`) |
| GET | /system-settings/attendance-thresholds | auth | Bands (`active_only?`) |
| GET | /system-settings/attendance-thresholds/{threshold_id} | auth | One band |
| POST | /system-settings/attendance-thresholds | admin | Create band (201): `{name, min_percentage, max_percentage?, color, badge_style, label, description?, order}` |
| PUT | /system-settings/attendance-thresholds/{threshold_id} | admin | Update band (set must stay valid) |
| DELETE | /system-settings/attendance-thresholds/{threshold_id} | admin | Delete band (204) |
| POST | /system-settings/attendance-thresholds/reset | admin | Reset to defaults (at-risk starts at the current minimum) |
| GET | /system-settings/settings | admin | Settings (`category?`) |
| GET | /system-settings/settings/{key} | admin | One setting |
| GET | /system-settings/my-network | admin | The admin's own internet address: `{address, suggested_network, is_private}` (`api.systemSettings.getMyNetwork`) |
| PUT | /system-settings/settings/{key} | admin | `{value: {...}, description?, is_active?}`. Can create `attendance_minimum`, `attendance_policy`, `academic_calendar_type`, `face_verification`. `face_verification` merges partial values; unknown keys, wrong types, out-of-range numbers and inconsistent pairs (`frames_max < frames_min`, `frontal_max_yaw ≥ head_turn_min_yaw`, `max_brightness ≤ min_brightness`) → 400. `attendance_minimum.percentage` must be in (0,100] and moves the band boundary |

### 2.18 Analytics, metrics, dashboards — `analytics.py`, `academic_metrics.py`, `session_metrics.py`, `comprehensive.py` — `api.analytics`, `api.academicMetrics`, `api.dashboard`
Every percentage comes from `services/attendance_metrics.py` (§3.7). Endpoints without
`scope` do not filter by role.

| Method | Path | Guard | Purpose |
|---|---|---|---|
| | | | *School-wide reports:* `class-averages`, `top-performers`, `subject-wise`, `insights`, `/streaks-badges/leaderboard` and `/attendance/summary` over the whole school also return `as_of` (when it was counted) and `refreshing`. At a large school they may be up to 15 minutes old. An older one is returned with `refreshing: true` while a new one is built: ask again a few seconds later |
| GET | /analytics/class-averages | admin/teacher | School-wide session-weighted average over the reporting term (`class_id?, term_id?`) |
| GET | /analytics/student-insights/{student_id} | auth+scope | Term metrics, policy-band risk, short-term trend |
| GET | /analytics/attendance-trends | auth+scope | Daily rate over the last `days` (`student_id?`) |
| GET | /analytics/weekly-breakdown | admin/teacher | Day-by-day for last `days` |
| GET | /analytics/top-performers | admin | `top_performers` (highest attendance) and `lowest_performers` (below the minimum, lowest first; no graduates), each up to `limit` (1–100), without removed students. Also `below_minimum` (how many there are) and `minimum_percentage`. `min_classes` (default 5), `term_id?` |
| GET | /analytics/subject-wise | admin/teacher | Per-subject over the reporting term |
| GET | /analytics/insights | admin/teacher | Rule-based insights (policy thresholds). Each has a button label `action` and where it leads, `target`: `semester_setup`, `calendar`, `attendance`, `lowest_attendance` or `trends` |
| GET | /analytics/dashboard-summary | admin/teacher | Today / 7 / 30-day summary. Each block has counts, `considered` (= `total_records`), `percentage` (null when no data), `has_data`, `band`, `band_label`, `eligible` and `eligibility_provisional` from `attendance_metrics`; the admin dashboard reads it |
| GET | /academic-metrics/calculate | auth | Planned instructional days/periods for a range (`start_date, end_date` required) |
| GET | /academic-metrics/current-semester | auth (+scope for `student_id`) | Planned days/periods for the reporting term + the student's metrics |
| GET | /academic-metrics/detailed-breakdown | auth | Instructional days with planned sessions |
| GET | /academic-metrics/summary | auth | `{total_academic_days, total_periods}` |
| GET | /academic-metrics/validate-data | auth | Instructional days without planned periods |
| GET | /session-metrics/comprehensive | auth+scope | Planned vs held sessions for a range |
| GET | /session-metrics/attendance-with-deviation | auth→own student | Own range attendance with planned/held context |
| GET | /session-metrics/deviation-summary | auth | Planned vs held days, unrecorded/cancelled counts |
| GET | /session-metrics/student-specific | auth→own student | Own range metrics |
| GET | /dashboard/stats | admin | Row counts of main tables (exact below 100,000 rows, the planner's estimate above; an exact count of 10M+ attendance rows is a multi-second scan) |
| GET | /sidebar/stats | admin/teacher | Sidebar counters (`attendance_rate` = today attended/considered; table totals are estimates above 100,000 rows, as in `/dashboard/stats`) |
| GET | /system/health | admin | Process/system health metrics |
| GET | /realtime/metrics | admin | System load, signed-in users, today's records (`processing_queue` is always 0) |
| GET | /attendance-with-details/ | auth→role-scoped | DEPRECATED: records with student/subject relations, paginated newest first. Optional `skip` (0), `limit` (100, 1–1000), `start_date`, `end_date`. `total_records` counts every match (estimate for an unfiltered admin call); also returns `skip, limit, returned, has_more` |
| GET | /student-performance/ | auth | DEPRECATED: per-student performance data |

### 2.19 Notifications — `routes/notifications.py` — `frontend/src/services/notificationService.ts`
These handlers accept only **student or admin** callers. Teachers get 403 and use `/teacher/notifications/*`.
One rule decides who a notification reaches: everyone, a faculty, a class (`target_faculty_id` + `target_semester`) or one user; expired and inactive ones are hidden. Read and dismissed state is per user.

| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /notifications/faculties | auth→admin | Faculties (with students) for targeting |
| POST | /notifications/ | auth→admin | Create notification. `individual` needs `target_user_id` (400 without, 404 unknown) |
| GET | /notifications/ | auth→student/admin | Notifications for the caller (`skip`, `limit` default 200, max 500) |
| PUT | /notifications/{notification_id}/read | auth | Mark read |
| DELETE | /notifications/{notification_id} | auth→admin | Delete for every recipient |
| GET | /notifications/inbox | auth→student/admin | Inbox (`only_unread, skip, limit`), excludes dismissed; includes `action_url` |
| POST | /notifications/{notification_id}/mark-read | auth→student/admin | Mark read (idempotent) |
| POST | /notifications/{notification_id}/dismiss | auth→student/admin | Dismiss one |
| POST | /notifications/dismiss-all | auth→student/admin | Dismiss all |

`POST /notifications/` also takes `send_email` (default false; 400 when email is off) and returns `emails_queued`. `GET /notifications/email-status` (admin) returns `{enabled, waiting, sent_last_24h, failed_last_24h}`.

### 2.20 Streaks and badges — `routes/streaks_badges.py` — `api.streaks`
Streak = trailing run of class days on which every countable record was attended. Uses the reporting term.

| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /streaks-badges/my-streaks | auth→own student | Own streaks (`period_days?, term_id?`) |
| GET | /streaks-badges/{student_id}/streaks | auth→admin | A student's streaks |
| GET | /streaks-badges/my-badges | auth→own student | Own badges |
| GET | /streaks-badges/{student_id}/badges | auth→admin | A student's badges |
| GET | /streaks-badges/leaderboard | auth | Admin: everyone. Others: own faculty (needs a student row) → `{leaderboard, total_students}` |

### 2.21 Debug (admin + DEBUG only) — `main.py`, `routes/subjects.py`
All return 404 unless `settings.debug` is true. The old `face-testing` router was removed.

| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /api/__routes | debug | Route list |
| GET | /subjects/debug-auth, /subjects/debug-test | debug | See §2.6 |

### 2.22 Change log — `routes/audit_log.py` — `api.auditLog`
| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | /audit-log | perm:view_audit_log | Changes to people, settings, terms, timetables and events, newest first. Filters: `entity_type`, `entity_id`, `actor_user_id`, `action` (unknown values → 422), `q` (summary or actor name), `from`/`to` (campus days, both included). `limit` 1–100 (default 50) |

Response: `{items: [{id, created_at, actor_user_id, actor_name, actor_role, action, entity_type, entity_id, summary, changes}], next_before_id, names}`. Pass `next_before_id` as `before_id` for the next page (`null` = no more). `changes` is `{field: {old?, new?}}`; a side is missing when there was none or it wasn't known. `names` maps the faculty, subject and teacher ids used in `changes` to names. Actions: `created`, `updated`, `deleted`, `deactivated`, `reactivated`, `password_changed`, `reset_link_issued`.

### 2.23 Misc
| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | / (no `/api`) | public | `{message, version, docs}` |
| GET | /health (no `/api`) | public | `{status: "healthy", version}` |
| GET | /health | public | At `/api/health`, for an outside monitor: `{status: "ok"\|"failing", checks: {database, scheduler, backup}}`; 503 when a check isn't `ok` or `off` (deployment.md) |

---

## 3. Key contracts

Shapes are taken from the handlers. `//` marks comments. Optional request fields are marked `?`.

### 3.1 Face check-in — `POST /face-recognition/mark-attendance` (student)
Full rules and check order: [face-verification.md §7](face-verification.md). Request:
```jsonc
{ "frames": ["<base64 jpeg>", "..."],     // burst, unmirrored; or legacy "image_data": "<base64>"
  "challenge_id?": "<hex>",               // from POST /face-recognition/challenge (purpose checkin)
  "presence_code?": "123456",             // shown in the classroom (§3.11)
  "subject_id?": 12, "session_id?": 345, "schedule_id?": 67 }
```
- With no ids, the server picks today's session of the student's cohort whose check-in window
  contains now (`find_checkin_session`). `session_id` takes precedence over `schedule_id`. A make-up
  session's id is also accepted in `schedule_id`.
- The server computes the status: `present` if now ≤ start + `late_after_minutes`, else `late`.
  The window is `[start - checkin_opens_minutes_before, min(end, start + checkin_closes_after_minutes))`.
  An existing record is never overwritten.
- **Business outcomes are always HTTP 200.** Response (`FaceCheckinResponse`):
```jsonc
// success
{ "success": true, "message": "Attendance marked successfully!" /* or "...as late." */,
  "attendance_marked": true, "status": "present"|"late", "current_status": "present"|"late",
  "student_id": 9, "confidence_score": 87.5, "session_id": 345, "subject_id": 12,
  "code": null, "window_state": null, "opens_at": null, "closes_at": null,
  "quality_issues": null, "retry_after_seconds": null }
// rejection (confidence_score is 0.0: scores are never revealed on failure)
{ "success": false, "attendance_marked": false, "code": "<code>", "message": "...",
  "confidence_score": 0.0, "student_id": 9?, "session_id": 345?,
  "current_status": "late"? /* already_recorded */, "window_state": "not_open"|"closed"?,
  "opens_at": "<iso>"?, "closes_at": "<iso>"?,
  "quality_issues": ["too_dark", "..."]? /* low_quality */, "retry_after_seconds": 240? /* too_many_attempts */ }
```
- Codes, in check order: `too_many_attempts`, `no_registered_face`, `subject_not_found`, `not_enrolled`,
  `between_terms`, `no_session_today`, `session_cancelled`, `window_closed`, `off_campus_network` (not a failure), `presence_code_required`,
  `presence_code_invalid`, `challenge_required`, `challenge_invalid`, `invalid_frames`, `no_face_detected`,
  `multiple_faces`, `low_quality`, `face_mismatch`, `turned_too_far` (not a failure), `liveness_failed`, `liveness_unavailable`,
  `spoof_suspected`, `already_recorded`.
- Failures that count towards the lock-out: `face_mismatch`, `liveness_failed`, `spoof_suspected`,
  `presence_code_invalid`, `challenge_invalid`. Every request writes one `face_verification_attempts` row.
  Failed face tests (`POST /face-recognition/test`) never lock check-in.
- Unexpected exceptions give HTTP 500 `{detail: {code: "internal_error", message}}` (logged as an attempt).
  A missing student profile gives 404 (from the `get_current_student` guard).

### 3.2 Student today — `GET /schedules/student/today?envelope=true` (student)
Without `envelope` the response is a bare `TodayScheduleItem[]`. `term_state` and `day_status`
also come in the `X-Term-State` / `X-Day-Status` headers. The list is empty between terms and on
holidays. Today's sessions are materialized and committed.
```jsonc
{ "date": "2026-10-18", "term_state": "active", "day_status": "instructional",
  "day_status_detail": { "instructional": true, "reason": null, ... },
  "items": [{
    "id": 67,                 // schedule id (session id for make-ups without a schedule)
    "schedule_id": 67, "session_id": 345, "session_date": "2026-10-18",
    "session_status": "scheduled|held|cancelled", "session_kind": "regular|makeup",
    "subject_id": 12, "subject_name": "...", "subject_code": "...",
    "faculty_id": 1, "faculty_name": "...", "day_of_week": "sunday",
    "start_time": "09:00", "end_time": "10:30", "semester": 3, "academic_year": 2026,
    "classroom": "...", "instructor_name": "...", "teacher_id": 4, "is_active": true, "notes": null,
    "duration_minutes": 90, "time_slot_display": "09:00 - 10:30",
    "is_cancelled": false, "cancellation_reason": null,
    "my_status": "present|late|absent|excused|null",
    "checkin_window": { "opens_at": "<iso>", "late_after": "<iso>", "closes_at": "<iso>",
                        "state": "not_open|open|closed" },
    "checkin_allowed": true,  // window open && my_status null && not cancelled
    "term_state": "active", "day_status": "instructional"
  }] }
```
A student with no `faculty_id` gets `{..., "day_status": "no_cohort", "items": []}`.
`GET /schedules/today` returns the same items for any user, with `my_status: null` and `checkin_allowed: false`.

### 3.3 Teacher register
**`GET /teacher/subjects/{subject_id}/students-with-attendance?semester=&date=&session_id=&faculty_id=`**
`semester` is required. `date` defaults to today. Sessions are materialized only for dates up to today.
- 403 "You are not teaching this subject" when the teacher has no schedule row or session snapshot for the subject+semester(+faculty).
- If `session_id` is not one of the teacher's sessions that day → 404 with `detail.code`.
- Without `session_id`, the default is the session in progress, else the most recently started, else the next.
```jsonc
{ "students": [{ "id": 31 /* students.id */, "student_id": "BIT-2023-001", "name": "...", "email": "...",
                 "semester": 3, "faculty_id": 1,
                 "attendance_status": "present|late|absent|excused|null",
                 "source": "teacher|admin|student_face|system_auto|legacy|null",
                 "record_id": 901, "excluded_from_metrics": false,
                 "enrolled": true /* false = has a record but left the cohort */,
                 "on_leave": false /* approved leave: "absent" is recorded as excused */ }],
  "date": "2026-10-18", "semester": 3, "subject_id": 12, "faculty_id": 1,
  "total_students": 40, "present_count": 30, "absent_count": 2, "late_count": 3, "excused_count": 0,
  "unmarked_count": 5, "is_cancelled": false, "cancellation_reason": null,
  "session": { /* selected slot */ "id", "session_id", "schedule_id", "subject_id", "faculty_id", "semester",
               "session_date", "status", "kind", "start_time", "end_time", "teacher_id", "cancelled",
               "cancellation_reason", "attendance_taken_at", "submitted_at", "finalized_at",
               "review_required", "review_reason" } | null,
  "sessions": [ /* all of this teacher's slots that day, same shape */ ],
  "can_edit": true, "edit_block_reason": null | "no_session" | "session_cancelled" | "session_not_started" | "edit_window_closed",
  "term_state": "active" }
```
With no session that day the response shows the cohort roster with any legacy session-less records, read-only.

**`POST /teacher/attendance/bulk-mark`** (`BulkAttendanceMarkRequest`)
```jsonc
{ "subject_id": 12, "semester": 3, "faculty_id": 1, "date": "2026-10-18",
  "attendance_records": [{ "student_id": 31, "status": "present", "reason?": "..." }],  // send changed rows only
  "session_id?": 345, "start_time?": "09:00", "time_slot?": "09:00-10:30", "period?": 1,
  "reason?": "batch reason (fills entries that need one)",
  "confirm_held?": false, "mark_remaining_absent?": false }
```
Response:
```jsonc
{ "success": true, "message": "Bulk attendance marking completed", "total_processed": 5,
  "success_count": 5, "failed_count": 0, "errors": null,
  "session_id": 345, "session_status": "held", "submitted": true,
  "created": 3, "updated": 1, "unchanged": 1,
  "results": [{ "student_id": 31, "status": "present", "outcome": "created|updated|unchanged", "record_id": 901 }] }
```
- Session resolution: `session_id` must match the subject, cohort and date (400 `session_mismatch`).
  Otherwise `resolve_session_for`. If several slots exist and exactly one belongs to the teacher,
  that one is used. Otherwise 409 `ambiguous_session` with `detail.slots: [{session_id, schedule_id, kind, status, start_time, end_time}]`.
- Errors: 400 `invalid_entries` (nothing is written when any entry is invalid). 409
  `session_cancelled`, `session_not_started`, `confirm_held`. 403 `not_session_teacher`,
  `edit_window_closed` (older than `teacher_edit_window_days`).
- Per-entry codes: `invalid_student`, `duplicate_entry`, `invalid_status`, `not_enrolled`,
  `excused_admin_only`, `reason_required`.
- A reason is required only when: changing a `student_face` record's status; status `excused` without approved leave;
  an admin overriding a `teacher` record; any edit after the teacher window (admins only).
  Writing the same status again changes nothing.
- `confirm_held`: a write or submission that would turn a `scheduled` session into `held` after
  `end + finalize_grace_minutes` fails with 409 `{code: "confirm_held", students_without_record}`
  unless `confirm_held: true`.

`POST /teacher/attendance/mark` (single): `{student_id, subject_id, date, status, session_id?, start_time?, time_slot?, reason?, notes?, confirm_held?}`
→ `{success, message, attendance_id, updated, outcome, status, session_id, session_status, results}`. It does not submit.

### 3.4 Admin and staff session endpoints (`routes/attendance.py`)
**Session payload** (`_serialize_sessions`, used by list, register, cancel, uncancel, clear-review, makeup):
```jsonc
{ "id", "session_id", "schedule_id", "kind", "status", "session_date", "start_time", "end_time",
  "subject_id", "subject_name", "subject_code", "faculty_id", "faculty_name", "semester", "term_id",
  "teacher_id", "teacher_name", "cancelled", "cancellation_reason", "cancelled_at", "cancelled_by_event_id",
  "attendance_taken_at", "submitted_at", "finalized_at", "review_required", "review_reason",
  "unrecorded": bool, "roster_size": 40, "recorded_count": 35,
  "status_counts": { "present", "late", "absent", "excused" } }
```
**`GET /attendance/sessions/unrecorded?from=&to=&faculty_id=&semester=&limit=200&offset=0`**.
The query keys are `from`/`to`. `limit` is 1-1000. Admin sees all sessions, a teacher only their own.
Only sessions on or after `tracking_start_date` with a non-empty roster are listed, plus review-flagged ones.
```jsonc
{ "sessions": [{ "id", "session_id", "session_date", "start_time", "end_time", "kind", "status",
                 "subject_id", "subject_name", "subject_code", "faculty_id", "faculty_name", "semester",
                 "teacher_id", "teacher_name", "has_teacher", "unrecorded", "review_required", "review_reason",
                 "age_days", "age_hours", "roster_size", "recorded_count" }],
  "schedules_without_teacher": 2,   // 0 for teachers
  "total": 57, "limit": 200, "offset": 0, "has_more": false }
```
**`GET /attendance/sessions/{id}/register`** → `{session: <session payload>, students: [...]}`. Each student:
`{student_id /* students.id */, student_number, name, email, semester, faculty_id, in_roster, on_leave, status|null, source|null, record_id|null, excluded_from_metrics, exclusion_reason}`.

**`POST /attendance/sessions/{id}/register`**
```jsonc
// request
{ "entries": [{ "student_id": 31, "status": "absent", "reason?": "..." }],
  "reason?": "...", "mark_remaining_absent?": false, "confirm_held?": false }
// response = RecordResult.to_dict() + extras
{ "success": true, "session_id": 345, "created": 1, "updated": 0, "unchanged": 0,
  "statuses": { "31": "absent" }, "record_ids": { "31": 902 }, "session_status": "held",
  "submitted": true, "held_transition": true, "source": "admin|teacher",
  "results": [{ "student_id", "status", "outcome", "record_id" }], "session": { /* payload */ } }
```
Errors are the same as §3.3 (400 `invalid_entries`, 409 `session_cancelled`/`confirm_held`/`session_not_started`, 403 `not_session_teacher`/`edit_window_closed`).

**Cancel / uncancel / clear-review**: `POST /attendance/sessions/{id}/cancel|uncancel|clear-review` with `{reason}`
→ `{success: true, session}`. A missing reason → 422 `reason_required`. Other errors: 409 `already_cancelled` / `not_cancelled` / `not_flagged`, 403 for a non-owner.
clear-review is admin-only.

**Make-up**: `POST /attendance/sessions/makeup`
`{subject_id, faculty_id, semester, session_date, start_time, end_time, teacher_id?, reason}` → `{success: true, session}`.
Errors: 400 for a missing field. 422 `reason_required` / `invalid_time_range` / `between_terms`. 403 `not_subject_teacher` / `forbidden`.
409 `slot_taken` / `session_overlap` / `blocked_by_event`.

**Metrics exclusion**: `PATCH /attendance/records/{id}/metrics-exclusion` `{excluded: bool, reason}` (admin)
→ `{success, id, record_id, session_id, status, excluded_from_metrics, exclusion_reason}`. Excluding sets `exclusion_reason: "admin"`.
`excluded` missing → 400. Reason missing → 422 `reason_required`. The change is audited as `metrics_exclusion`.

**Audit**: `GET /attendance/records/{id}/audit` returns a list ordered by `changed_at`:
`[{id, action, old_status, new_status, old_source, new_source, changed_by, changed_by_name /* "System" when null */, changed_at, reason, session_id, context}]`.
Actions: `create, update, session_cancelled, session_uncancelled, session_submitted, finalize, legacy_backfill, metrics_exclusion`.

### 3.5 `POST /attendance/mark-bulk` (admin register submission)
```jsonc
{ "subject_id": 12, "date?": "2026-10-18" /* default today */,
  "students": [{ "student_id": 31, "status": "present", "reason?": "..." }],
  "session_id?": 345, "start_time?": "09:00", "faculty_id?": 1, "semester?": 3,
  "reason?": "...", "confirm_held?": false, "mark_remaining_absent?": false }
```
- Session resolution: `session_id` (400 `session_subject_mismatch` if it belongs to another
  subject). Otherwise `subject_id` + date + optional `start_time` + cohort. The cohort is explicit
  `faculty_id`+`semester`, or else the listed students' common cohort (400 `ambiguous_cohort` if
  they differ).
- Several slots match → 409 `ambiguous_session` (+`slots`). No session → 404 `session_not_found`.
- An empty `students` list is allowed only with an explicit session (`session_id` or
  faculty+semester) and `mark_remaining_absent: true`. Otherwise 400 "No students provided in request".
- Only the listed students are written, plus roster students without a record when `mark_remaining_absent` is set. The old cascade mode is gone.
```jsonc
{ "success": true, "message": "Bulk attendance marked successfully", "mode": "normal",
  "created_records": 3, "updated_records": 1, "unchanged_records": 0,
  "date": "2026-10-18", "subject_id": 12, "session_id": 345, "session_status": "held", "submitted": true,
  "results": [{ "student_id", "status", "outcome", "record_id" }] }
```

### 3.6 `POST /attendance` (admin single write, not a submission)
```jsonc
{ "student_id": 31, "status": "late", "subject_id": 12, "date?": "2026-10-18", "start_time?": "09:00",
  "session_id?": 345, "reason?": "...", "confirm_held?": false }
```
→ `{success, id, studentId, classId, subjectId, date, status, confidence_score: null, marked_by, session_id, session_status, outcome}`.
If the session is still `scheduled` after `end + grace`, the write needs `confirm_held: true`. Without it:
409 `{detail: {code: "confirm_held", message, details: {students_without_record, session_id}, students_without_record, session_id}}`.
The client should confirm with the user and resend with `confirm_held: true`.

### 3.7 Metrics block (Rule §8 / §13.12)
`services/attendance_metrics.py` is the only percentage implementation. The block comes from
`summarize_counts` and appears per subject, overall, and flattened on many legacy responses.
```jsonc
{ "percentage": 83.33 | null,      // null when considered == 0 (never 0 for "no data"); 2-dp display rounding
  "has_data": true,                  // considered > 0
  "attended": 25,                    // present (+ late when policy.late_counts_as_attended)
  "considered": 30,                  // countable: held session, present/late/absent, not excluded
  "present": 22, "late": 3, "absent": 5,
  "excused": 1,                      // never counted
  "cancelled_sessions": 2,
  "unrecorded": 1,                   // cohort sessions still scheduled after end+grace (on roster, >= tracking_start_date)
  "eligible": true | null,           // exact fraction >= minimum; null when no data. Overall = ALL subjects eligible
  "all_subjects_eligible": true|null,// overall blocks only (alias)
  "eligibility_provisional": true,   // unrecorded > 0
  "band": "good" | null, "band_label": "Good" | null,
  // legacy numeric fields: always numbers, 0.0 when no data
  "percentage_present": 83.33, "attendance_rate": 83.33, "attendance_percentage": 83.33,
  "total_classes": 31                // considered + excused
}
```
- Window: `[max(term.start, enrollment_start), min(term.end, as_of)]` over the reporting term
  (the current term, else the most recent ended active term). `term_id` overrides it.
- Responses add `term: {id, name, start_date, end_date} | null`, `term_state`, and often
  `window: {start, end}`.
- `StudentMetrics.to_dict()` also has `overall`, `per_subject[]` (`subject_id, subject_name,
  subject_code` + block), `counts`, `eligibility: {eligible, provisional, minimum_percentage,
  all_subjects_eligible}`, `band`, `streak: {current, longest}`, `policy`.
- Consumers: `/attendance/summary` (+ `scope: "student"|"aggregate"`), `/attendance/student-subject-breakdown/{id}`,
  `/student-attendance/*`, `/student-calendar/*`, `/analytics/*`, `/academic-metrics/current-semester`,
  `/teacher/subjects/{id}/analytics`, `/streaks-badges/*`, `/sidebar/stats`.

### 3.8 Terms — `/admin/semester-config` (admin)
Create body (`SemesterConfigRequest`). PUT takes the same fields, all optional, and the merged
result is re-validated:
```jsonc
{ "semester_name": "Fall 2026", "start_date": "2026-09-01", "end_date": "2027-01-15",
  "semester_number?": 1 /* 1-8, default next in year */, "academic_year?": 2026 /* default start year */,
  "total_weeks?": 20, "exam_week_start?": "2027-01-04", "exam_week_end?": "2027-01-10",
  "is_active?": true, "is_current?": "ignored (computed)" }
```
Item:
```jsonc
{ "id", "semester_number", "academic_year", "semester_name", "name", "start_date", "end_date", "total_weeks",
  "exam_week_start", "exam_week_end", "is_current", "is_active", "state": "current|upcoming|past|inactive",
  "created_by", "created_at", "updated_at" }
```
- Validation (end > start, exam window inside the term, academic year 2000-2100) → 400
  `{detail: "msg; msg"}`. Overlap with another active term → **409** `{detail: message}`. Both run
  under an advisory lock.
- `GET /validate/dates` → `{valid: true, message}`, 400 (string detail), or 409 `{detail: {message, conflicts: [{id, name, start_date, end_date}]}}`.
- `GET /current` → item + `term_state: "active"`, or 404 `{detail, term_state: "between_terms"|"no_terms"}`. (A direct `JSONResponse`, so `term_state` sits at the top level.)
- `DELETE /{id}` → 204 (deactivates). `POST /{id}/set-current` → 410.
- After any term change, call `api.attendancePolicy.invalidate()` in the frontend.

### 3.9 `GET /system-settings/attendance-policy` (any authenticated user)
```jsonc
{ "minimum_percentage": 75, "late_counts_as_attended": true,
  "checkin_opens_minutes_before": 10, "late_after_minutes": 10, "checkin_closes_after_minutes": 30,
  "finalize_grace_minutes": 30, "teacher_edit_window_days": 7,
  "weekly_off_days": ["saturday"],
  "bands": [{ "name": "excellent", "label": "Excellent", "min": 90, "max": null, "color": "..." }, ...],
          // highest band first; max is exclusive (= next higher band's min), null for the top band
  "term_state": "active|between_terms|no_terms",
  "current_term": { "id", "name", "start_date", "end_date", "exam_week_start", "exam_week_end" } | null,
  "reporting_term": { "id", "name", "start_date", "end_date" } | null,
  "auto_absent_lookback_days": 3, "exam_days_suspend_classes": true, "low_turnout_review_percentage": 20, "calendar_type": "...",
  "tracking_start_date": "2026-10-01" | null, "timezone": "Asia/Kathmandu", "today": "2026-10-18" }
```
The numbers above are only examples. Read the real values from this endpoint (or `services/attendance_policy.py`) and never hard-code 75/85/90.

### 3.10 Auto-absent
- `POST /auto-absent/trigger` (admin+) takes an optional body `{"date": "YYYY-MM-DD"}`. The date
  must not be in the future, must be at most 30 days back, and must fall inside an active term.
  Otherwise **400** `{detail: message}`. It runs the same code path as the scheduler. Only `held`
  sessions are finalized: roster students without a record get `absent` with source `system_auto`.
  Unrecorded sessions are never auto-absented. Sessions held only by a few student check-ins are
  flagged `review_required` instead (domain-rules §6). Re-running is idempotent.
```jsonc
{ "success": true /* false when skipped */, "message": "...", "records_created": 4,
  "expired_classes_processed": 2, "students_already_marked": 70, "timestamp": "<iso>",
  "processed_date": "2026-10-18", "target_date": null, "skipped": null | "<reason, e.g. lock held>",
  "job_run_id": 88, "sessions_materialized": 12, "sessions_finalized": 2, "sessions_skipped": 0,
  "unrecorded_sessions": 3, "triggered_by": 1 }
```
- `GET /auto-absent/status` (admin+) returns `{auto_absent_enabled, scheduler_enabled_in_process,
  scheduler_running, current_time, timezone, in_schedule_window, schedule_window,
  expired_classes_ready_to_process, next_scheduled_run, unrecorded_sessions, last_run: {id, status,
  started_at, finished_at, triggered_by, params, result, error} | null, term_state,
  finalize_grace_minutes, notes}`.
- `GET /auto-absent/runs?limit=20` (admin+) returns `[{id, job_name, status, started_at,
  finished_at, duration_seconds, triggered_by, triggered_by_name, trigger, params, result, error}]`,
  newest first.
- Legacy `POST /attendance/auto-absent?target_date=` returns `{success, message, processing_date,
  triggered_by (email), triggered_at, ...run result keys}`.

---

### 3.11 Presence code and attempts (`routes/attendance.py`, staff owner)
`GET /attendance/sessions/{id}/presence-code`:
```jsonc
{ "session_id": 345, "code": "482913", "digits": 6, "period_seconds": 30, "expires_in_seconds": 17,
  "server_time": "<iso>", "required": true,                      // policy.require_presence_code
  "checkin_path": "/student/attendance/mark?session=345&code=482913",  // QR = origin + path
  "window": { "opens_at": "<iso>", "closes_at": "<iso>", "late_after": "<iso>", "state": "not_open"|"open"|"closed" },
  "subject_name": "Data Structures", "start_time": "10:00", "end_time": "11:00" }
```
The code rotates every period; check-in accepts the current and the previous code.

`GET /attendance/sessions/{id}/checkin-count`:
```jsonc
{ "session_id": 345, "roster_size": 60, "checked_in": 42, "late": 3, "on_leave": 1 }  // late is part of checked_in
```

`GET /attendance/sessions/{id}/face-attempts`:
```jsonc
{ "session_id": 345,
  "attempts": [{ "id": 1, "student_id": 9, "student_name": "…", "roll_number": "…", "outcome": "face_mismatch",
                 "counts_as_failure": true, "similarity": 0.21, "liveness_score": 0.93, "created_at": "<iso>" }],
  "summary": { "total": 12, "successes": 9, "failures": 2, "by_outcome": { "success": 9, "face_mismatch": 2, "low_quality": 1 } } }
```

### 3.12 Face enrolment — `POST /face-recognition/register-face-multi` (student)
Request `{images: string[], consent: true, challenge_id?: string}` (`register-face` also accepts legacy `image_data`).
Success (200):
```jsonc
{ "success": true, "message": "…",
  "details": { "images_processed": 3, "valid_images": 3, "poses": { "front": 1, "left": 1, "right": 1 },
               "template_count": 3, "model": "insightface/buffalo_l",
               "image_results": [{ "index": 0, "valid": true, "pose": "front"|"left"|"right"|null, "issues": [] }] } }
```
Errors use `{detail: {code, message, details}}`: 409 `already_enrolled`, 409 `enrolment_locked`,
400 `consent_required`, 400 `challenge_required` / `challenge_invalid`, 400 `invalid_frames`
(`{min_images, max_images, received}`), 422 `low_quality` (`{image_results, valid_images, required, quality_issues}`),
422 `pose_coverage` (`{missing_poses, pose_issues, image_results}`; each image result has `direction`), 503 `liveness_unavailable`, 422 `spoof_suspected`,
409 `duplicate_face` (the other student is never revealed). Frame issue codes (`turned_too_far` too): `invalid_image`, `no_face`,
`multiple_faces`, `low_confidence`, `too_small`, `too_blurry`, `too_dark`, `too_bright`.

## 4. Changing endpoints

- **New route**: add it to the router module. Register a new module in `main.py` with
  `prefix="/api"`. Put static paths before catch-all `/{id}` paths (see `/attendance/{attendance_id}`
  and `/admins/me`).
- **Guards**: use `dependencies.py` helpers (`require_admin_role`, `require_teacher_or_admin`,
  `get_current_teacher`, `get_current_student`, `require_debug_admin`, `resolve_student_scope`).
  Do not compare `user.role` to strings.
- **Rules**: do not put attendance rules in routes. Use `attendance_recording.record_attendance`
  (all teacher/admin writes), `student_self_checkin`, `class_sessions.*` (materialize, resolve,
  cancel, make-up, unrecorded), `attendance_metrics.*` (every percentage), `term_service`,
  `attendance_policy`, `auto_absent_service`. Get "now"/"today" from `app.core.clock`
  (`app_now`, `app_today`), never from `datetime.now()`.
- **Errors**: raise or catch `DomainError`. Translate with `err.to_http_exception()`, the local
  `_domain_http`/`_http_error` (attendance and teacher routes, which give `invalid_entries` → 400),
  or `err.to_legacy_response()` where clients read `success`.
- **Frontend**: add the call to the matching `api.<namespace>` in `client.ts`. The error helpers
  there expose `status`, `code`, `errors` (`ApiErrorInfo`) from `detail`.
- **Regenerate this inventory** (stub InsightFace first, as `backend/tests/conftest.py` does):
  ```python
  from tests.support import testenv; testenv.configure_environment()
  from tests.support import fake_face; fake_face.install()
  from app.main import app; from fastapi.routing import APIRoute
  for r in app.routes:
      if isinstance(r, APIRoute):
          deps = [getattr(d.call, "__name__", "") for d in r.dependant.dependencies]
          print(sorted(r.methods), r.path, r.endpoint.__module__, r.endpoint.__name__, deps)
  ```
  Run it from `backend/` with `venv/Scripts/python.exe`.
