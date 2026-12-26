# Attendance domain rules (authoritative)

These are the business rules the backend implements. Code cites them by section, as in `Rule §13.3` inside docstrings; the section numbers come from the original design document and are kept so those references still resolve. If you change a rule, update this file in the same change and keep the code citations accurate.

Where the code implements each part:

| Area | Module |
|---|---|
| Clock | `backend/app/core/clock.py` |
| Policy settings | `backend/app/services/attendance_policy.py` |
| Terms | `backend/app/services/term_service.py` |
| Instructional days and expected sessions | `backend/app/services/instructional_calendar.py` |
| Class sessions | `backend/app/services/class_sessions.py` |
| Writing attendance | `backend/app/services/attendance_recording.py` |
| Percentages, eligibility, streaks, day statuses | `backend/app/services/attendance_metrics.py` |
| Automatic absences (the finalizer) | `backend/app/services/auto_absent_service.py`, scheduled by `scheduler_service.py` |
| Grading rules, GPA | `backend/app/services/grading.py` |
| Result sheets (marks, publishing) | `backend/app/services/results.py` |
| Retakes | `backend/app/services/retakes.py` |
| Leave requests | `backend/app/services/leave.py` |
| Exams (timetable, rooms, seats, who may sit) | `backend/app/services/exams.py` |
| Course materials | `backend/app/services/materials.py` |
| Assignments, handed-in work and its marks | `backend/app/services/assignments.py` |
| Fees, students' accounts, payments and receipts | `backend/app/services/fees.py` |
| Guardians and what they may see | `backend/app/services/guardians.py` |
| Applications of new students | `backend/app/services/admissions.py` |
| Library books, loans and rules | `backend/app/services/library.py` |
| Hostels, rooms, places and monthly hostel fees | `backend/app/services/hostel.py` |
| Staff records and contracts | `backend/app/services/hr.py` |
| Salaries and payslips | `backend/app/services/payroll.py` |
| Paid and unpaid leave of staff | `backend/app/services/leave_balance.py` |
| The university's name and logo | `backend/app/services/university.py` |
| What is printed on ID cards | `backend/app/services/id_cards.py` |
| What a class shares: who may open and change it, stored files | `backend/app/services/class_content.py` |
| Errors | `backend/app/services/domain_errors.py` (`DomainError`) |

Routes must call these services. They must not re-implement any of these rules.

---

## 0. Principles
1. **Attendance belongs to a class session**: one timetable slot on one date. It is never "subject per day" or "per day".
2. **No fabricated data.** An absence can only be recorded for a session that was held, meaning someone took attendance. A session nobody recorded is *unrecorded*: it appears for follow-up, is never turned into absences, and is never counted in percentages.
3. **Never silently overwrite.** Every change to an existing record writes an audit row recording the old and new values, who made the change, when, and why. Application code never deletes attendance history.
4. **One implementation per rule** (see the table above). The frontend never recomputes policy or percentages.
5. **One clock.** Every "today" or "now" decision uses `Asia/Kathmandu` through `app/core/clock.py` (`app_now()`, `app_today()`, `combine_local(d, t)`, `local_naive(dt)`). Tests freeze time with `set_now_provider(fn)` and `reset_now_provider()`. Never use `datetime.now()` or `date.today()` in business logic, and never use `CURRENT_DATE` in SQL.
6. **Backward-compatible APIs.** Endpoint paths and existing response fields stay; changes only add fields.

## 1. Policy settings (`get_attendance_policy(db)`)
Settings are read from `system_settings`, with a fallback default when a value is missing or invalid.

| Field | Source | Default |
|---|---|---|
| `minimum_percentage` | `attendance_minimum.percentage` | 75 |
| `weekly_off_days` | `academic_calendar_type` (`nepal` → Saturday; other → Saturday and Sunday) | Saturday |
| `checkin_opens_minutes_before` | `attendance_policy` JSON | 10 |
| `late_after_minutes` | `attendance_policy` | 10 |
| `checkin_closes_after_minutes` | `attendance_policy` | 20 |
| `finalize_grace_minutes` | `attendance_policy` | 15 |
| `teacher_edit_window_days` | `attendance_policy` | 7 |
| `late_counts_as_attended` | `attendance_policy` | true |
| `auto_absent_lookback_days` | `attendance_policy` | 7 |
| `exam_days_suspend_classes` | `attendance_policy` | true |
| `low_turnout_review_percentage` | `attendance_policy` (0–100; 0 turns the check off) | 20 |
| `tracking_start_date` | `attendance_policy` (written by the migration) | migration date (2026-10-18) |
| bands | `attendance_thresholds` table, as contiguous half-open bands `[min, next_min)` | excellent ≥90, good ≥85, warning ≥75, critical <75 |

The boundary between "warning" and "critical" always equals `minimum_percentage`; the policy loader enforces this. `PUT /system-settings/settings/attendance_policy` merges the new values into the stored JSON. `tracking_start_date` can never be changed or cleared through it. The frontend reads all of this from `GET /system-settings/attendance-policy` and must not hard-code 75/85/90.

## 2. Terms (`term_service`)
- **The source of truth is `semester_configurations`.** It holds university-wide periods. A term is active when `is_active = true`.
- The current term is the active term whose `[start_date, end_date]` contains today. There are no month-based guesses. If no term contains today, the state is `between_terms` (or `no_terms` if none exist at all). In that state:
  - no sessions are created;
  - auto-absent does nothing;
  - "today's classes" is empty;
  - metrics report on the most recent past term (`get_reporting_term`).
- **Admins are reminded before classes stop** (`term_readiness`): from 30 days before the last term ends when no active term follows it, and from 30 days before a term starts, or while it runs, when it has no active timetable slot or a faculty with current students has none in it.
- The stored `is_current` column is not authoritative. APIs compute it from dates.
- Validation on create and update:
  - end must be after start;
  - the exam window must lie inside the term, with start ≤ end;
  - active terms must not overlap (checked under an advisory transaction lock);
  - the academic year must be between 2000 and 2100.
  Deleting a term deactivates it; terms are never hard-deleted.
- **The academic year is a label only**, both on `class_schedules` and on `semester_configurations`. Never compare it with the calendar year. A timetable row applies to a date when the row is active and the date falls inside the teaching window of the row's own term (§9).
- The teaching window is the term minus the exam window `[exam_week_start, exam_week_end]`, when the exam window is set and `exam_days_suspend_classes` is on.
- The legacy `AutomaticSemesterService` and `academic_calendar_config` override no longer decide the term. The override's write endpoints return 410.

## 3. Instructional days (`instructional_calendar`)
A timetable row `S` produces an expected session on date `D` only when all of these hold:
1. `S.is_active`, and `D`'s weekday equals `S.day_of_week`. The DB enum stores names like `'SUNDAY'`; use `weekday_to_day_of_week(date)`.
2. `D` is inside the teaching window of an active term, and `S.term_id` is that term.
3. `D`'s weekday is not in `weekly_off_days`.
4. No active HOLIDAY covers `D` for that cohort. "Covers" means `start_date ≤ D ≤ coalesce(end_date, start_date)`, the event's faculty is NULL or matches, and its subject is NULL or matches. A holiday with explicit start and end times suppresses only the slots that overlap those times. A half-day holiday without times counts as a full day.
5. If `exam_days_suspend_classes` is on, no active EXAM event covers `D`, unless that event has `attendance_required = true`. The same scope and time-overlap rules apply.
6. CLASS "marker" events are not required. SPECIAL_EVENT never suppresses classes.

`day_status(db, d, faculty_id)` explains a day as instructional, `weekly_off`, `holiday`, `exam` or `between_terms`. Several events on one day are legal, so never use `scalar_one_or_none()` to look up events.

## 3a. Classes and class history (`cohort_history`)
- A student's current class (cohort) is `students.faculty_id` + `semester`, joined on `max(enrollment_start, cohort_since)`. Finished stays are rows in `student_cohort_periods`, with both dates inclusive.
- **Moving class** (`move_student`) takes effect today: the old class is kept as a period ending yesterday, and `cohort_since` becomes today. A stay of less than a full day is not kept.
- **Correcting a mistake** (`correct_mistake: true` on `PUT /students/{id}`) changes the class without recording a move: the old value was never true.
- **Every class list is for a date.** `roster_conditions(faculty, semester, date)` returns the students in the class now, plus those who were in it on that date. So after a move, last week's register still lists the student, the finalizer still marks them absent there, and sessions of a class everyone has left stay on the unrecorded list.
- Metrics attribute unrecorded and cancelled sessions per stay. Teacher analytics for a finished term list the class as it was on the term's last day.
- Moves made before `y20261224_cohort_history` were not recorded.

## 3b. Promotion and graduation (`promotion`)
- A faculty lasts `faculties.duration_semesters` semesters (1–8, default 8).
- **Promoting a faculty** (`POST /promotions/{faculty_id}`, `manage_students`) moves every active student who has started (`enrolled_on` not after today) to the next semester from today, as a normal move (§3a, reason `promoted`). Students in the last semester graduate. Students named as repeating stay where they are.
- **It asks before doing something unusual.** Without the matching `accepted_warnings` it returns 409 `confirm_promotion` when a term is still running (`term_in_progress`) or the faculty was promoted in the last 60 days (`recently_promoted`). It returns 409 `students_changed` when the number of students isn't the one the admin saw. The faculty row is locked, so two promotions can't both run.
- **Graduates** (`students.graduated_on`) are off every class list, check-in, class notification and automatic absence from that date. They keep their login, records and last class.
- **Undo:** `graduated_on: null` on `PUT /students/{id}` puts one student back. There is no undo for a whole faculty.

## 3c. Importing students (`student_import`)
- An admin with `manage_students` adds up to 5,000 students from one CSV file (UTF-8; comma, semicolon or tab). Needed columns: `full_name`, `email`, `faculty` (name or code), `semester`. Optional: `student_id`, `batch` (default: this year), `phone_number`, `emergency_contact`, `enrolled_on`. Other columns are listed as unused.
- **Check, then import.** Checking changes nothing and lists every problem with its line number. Importing checks again and creates every new student or nobody; it is refused when the number of new students isn't the one the admin saw.
- **Repeating a file is safe.** Students already in Cohort (same email, and same student ID if the file has one) are left unchanged. The same email with another ID, an ID that belongs to someone else, or an email of a teacher or admin is a problem.
- Without a student ID, the next free number of the faculty and year is used (`CSCI2026001`).
- **No password is made up or shared.** Each new account has a random password nobody knows and a single-use link, valid for 14 days, to set its own. The links are returned once; while email is on, each student is also emailed one. A lost or expired one is replaced through "Forgot password" or an admin's reset link. Setting a password ends every other open link of that account. The same goes for students, teachers and admins added one by one (`services/account_setup.py`): the form has no password field, and while email is on the office first confirms the address.
- **Photos come after the import.** An admin adds them with files named after the student ID. A student without one can't register their face (face-verification.md §8b).

## 3d. Importing teachers (`teacher_import`)
- An admin with `manage_teachers` adds up to 5,000 teachers from one CSV file. Checking, importing, repeating a file and passwords work as for students (§3c; the shared part is `csv_import`).
- Needed columns: `full_name`, `email`. Optional: `teacher_id`, `faculty` (name or code), `department`, `phone_number`, `office_location`. Without a teacher ID, the next free one of the year is used (`TCHR2026001`).
- The import doesn't give anyone classes; that is done in the teacher list or the timetable.

## 4. Class sessions (`class_sessions` table and service)
- **Columns:** `schedule_id` (SET NULL on schedule delete), snapshot columns (`subject_id`, `faculty_id`, `semester`, `term_id`, `session_date`, `start_time`, `end_time`, `teacher_id`), `status`, `kind` (`regular` or `makeup`), `attendance_taken_at`, `submitted_at`/`submitted_by`, `finalized_at`, `cancelled_at`/`cancelled_by`/`cancellation_reason`, `cancelled_by_event_id`, `review_required`/`review_reason`.
- **Uniqueness:**
  - `uq_class_session_slot (subject_id, faculty_id, semester, session_date, start_time)`;
  - partial unique `(schedule_id, session_date)` for regular sessions, so editing a timetable time on the same day can't create a duplicate. Time edits take effect from the next day's sessions.
- **Creating sessions:**
  - The scheduler creates every expected session for dates in `[max(tracking_start_date, today − lookback_days), today]`. It skips cohorts with no enrolled active students.
  - **Catch-up after downtime:** if the last successful run (`job_runs`) materialized only up to an earlier date, the window starts from that date instead, still never before `tracking_start_date`. So a server that was off for longer than the look-back still creates the missed sessions, and they surface as unrecorded rather than silently never existing. The first run ever uses the plain look-back.
  - Request paths call `ensure_sessions_for(...)` to create them on demand; this is idempotent. Today's classes, unrecorded lists and metrics read `class_sessions`, never the timetable multiplied by dates.
  - A regular or make-up session can never be created before `tracking_start_date` (error `before_tracking_start`).
- **Status transitions:**
  - `scheduled → held`: the first write from a teacher, admin or student face check-in with status present, late or absent, or an explicit register submission. Writing `excused` never changes the session's status.
  - `scheduled|held → cancelled`: by an admin, or the owning teacher within their edit window. A reason is required, and past or future sessions both qualify. Existing records are kept; they are simply left out of every metric while the session is cancelled. Audited.
  - `cancelled → previous state`: un-cancel, by the same people, with a reason. The session returns to `held` if it has real records or was submitted, otherwise to `scheduled`. Audited.
- **Unrecorded** is derived, not stored. A session is unrecorded when all of these are true:
  - `status = scheduled`;
  - `end + finalize_grace < now`;
  - `session_date ≥ tracking_start_date`;
  - its cohort has at least one enrolled active student.

  `GET /attendance/sessions/unrecorded` (paged) lists these together with sessions flagged `review_required`. Resolving one means either submitting the register as **held** (optionally with `mark_remaining_absent`) or cancelling it as **not held**.
- **Make-up sessions** are created by an admin, or by a teacher of that subject and cohort. They must fall inside an active term, not on a holiday, and not in a slot already taken (`slot_taken`, 409).
- **Calendar events drive sessions.** Creating, editing or deactivating a HOLIDAY, EXAM or CANCELLED_CLASS event updates the sessions it covers in the same transaction:
  - Sessions with no real records become `cancelled`, with `cancelled_by_event_id` set.
  - Sessions that already have real records get `review_required`.
  - Deactivating the event restores the sessions it cancelled and clears the review flags it set.
  - An admin can clear a review flag and keep the session as it is with `POST /attendance/sessions/{id}/clear-review`, which requires a reason.

## 5. Recording attendance (`attendance_recording`): the only writer apart from the finalizer
- **New fields on `attendance_records`:**
  - `session_id`;
  - `source` (`teacher`, `admin`, `student_face`, `system_auto` or `legacy`);
  - status `excused`;
  - `excluded_from_metrics` and `exclusion_reason`.

  New code never writes per-student `cancelled` rows; cancellation lives on the session. The legacy columns (`date`, `subject_id`, `time_slot`, `method`, `location`, `marked_by`, `time_in`) are still filled in for compatibility; `location = 'AUTO_ABSENT_SYSTEM'` is used only for `system_auto` rows.
- **Who may write:**

| Actor | Allowed |
|---|---|
| Student (face check-in) | Only their own record, for today's session in their cohort, while the session is not cancelled and they are enrolled. The check-in window is `[start − opens_before, min(end, start + closes_after))`. Status is `present` if `now ≤ start + late_after`, otherwise `late`. A student never overwrites an existing record (`already_recorded`). The endpoint returns HTTP 200 with `{success:false, code}` for rule rejections. |
| Teacher | Only sessions they own (`session.teacher_id`, or the schedule's `teacher_id`). The session must not be in the future and must not be cancelled; only enrolled students; within `teacher_edit_window_days` of the session date. Statuses: present, late or absent; `excused` only for a student on approved leave (§5b). |
| Admin | Any record. The session must not be in the future. `excused` without approved leave is admin-only. |
| `system_auto` (finalizer) | Only `absent` (or `excused` for a student on approved leave), and only where no record exists. It never updates a record. |

- **When a reason is required:** changing the status of a `student_face` record; setting `excused` without approved leave; an admin overriding a teacher's record; any edit after the teacher's edit window. Overriding `system_auto`, `legacy` or `admin` rows by a teacher needs no reason, though it is still audited, and it updates the row's provenance fields. Bulk endpoints accept a single batch-level `reason`. Writing the same value again does nothing and creates no audit row.
- **`confirm_held`:** any write that would turn a `scheduled` session that is already past `end + grace` into a held one requires `confirm_held = true`. That includes register submissions. Without it the server returns 409 `{code: "confirm_held", students_without_record}`. The reason: saving one correction on an unrecorded past class would otherwise mark the session held, and the finalizer would then mark the other N−1 students absent without warning.
- **Write flow:** run face matching outside the lock, then `SELECT … FOR UPDATE` the session row, load its records, validate every entry (a batch is all-or-nothing: `400 invalid_entries` with per-entry errors), do a plain insert or update, write the audit rows, and let the route commit.
- **Removed behaviours:** the admin "cascade/recovery" mode that wrote absences for every subject of the week; the inline auto-absent inside face marking; rosters that showed unmarked students as "absent". Unmarked now means `null`.

## 5b. Leave (`leave`)
- **Students and teachers ask, an admin with `manage_leave` decides.** `services/leave.py` is the only writer of `leave_requests`. A request has a type (`sick`, `family`, `official`, `other`), a first and last day and a reason.
  - It covers whole days, at most 90, and starts at most 14 days ago and at most 180 days ahead. Older absences are corrected by an admin in Attendance.
  - A person's waiting and approved leave can't overlap.
  - The staff office (`manage_hr`) can record leave of anybody with a staff record that was agreed on without a request: it is approved at once, and may last a year and start up to a year from today (§18). This is the only way for people without an account.
- **Status:** `pending → approved | rejected`, and `pending | approved → cancelled`.
  - Rejecting, and cancelling approved leave, need a reason, which the person can read.
  - The person can withdraw a waiting request, or approved leave until the day it starts. After that only an admin can cancel it.
- **Reasons can be medical.** Only the person and admins with `manage_leave` can read requests. A staff record (§18) shows the type and days of leave, not the reason. Registers show only that a student is on leave, and notifications and the change log leave the reason out (the request keeps its own history: who decided and when).
- **Approved student leave makes absences excused, nothing else.** Someone who attends anyway is present or late.
  - On approval, existing absences on those days become `excused` (source `admin`, audited). Records excluded from metrics stay as they are.
  - Later, an absence is recorded as `excused` whether it comes from a teacher, from "mark the rest absent" or from the finalizer. Only an admin who marks that student `absent` explicitly overrules the leave.
  - Such a record points to the leave (`leave_request_id`). A teacher's "absent" that becomes `excused` still marks the class as held.
  - Cancelling approved leave turns exactly the records that point to it back into `absent`. Records an admin excused by hand, or corrected since, stay.
- **Teacher leave changes nothing in attendance.** The admin sees which classes fall on those days; each class still has to be cancelled or taken by someone else.
- **Paid and unpaid.** When deciding on leave of a teacher, the admin sees how many working days it takes and how many of them are unpaid (§18). Teachers see what they have taken this year.
- **Notifications:** admins with `manage_leave` hear about new requests; the person hears about the decision and a cancellation by an admin.
- **Locking:** a decision locks the request, then the classes on its days, so a register or finalizer running at the same time can't miss it.

## 6. Automatic absences (the finalizer, `auto_absent_service.run()`)
- **Which sessions it finalizes:**
  - status `held`, not cancelled, not `review_required`, not covered by a suppressing event;
  - `finalized_at IS NULL`;
  - inside an active term;
  - `session_date ≥ tracking_start_date`, so legacy held sessions are left exactly as recorded and never get retroactive absences;
  - `end + finalize_grace ≤ now`.

  Lookback only limits how far back sessions are *created*. Every eligible held session gets finalized.
- **What it does to each session**, in one transaction per session: every enrolled student without a record gets an `absent` row with `source = system_auto`, `method = other`, `location = AUTO_ABSENT_SYSTEM`. Students on approved leave get `excused` instead, without the location (§5b). It then writes one `finalize` audit row and sets `finalized_at`.
- **Who is enrolled:** active users who were in the cohort on the session date (§3a), where `enrollment_start = coalesce(enrolled_on, created_at at local time)`.
- **Sessions nobody took attendance for (`scheduled`) are never auto-absented.**
- **Low turnout goes to review.** One student's check-in makes a session `held`, so it must not mark the whole class absent on its own. The finalizer sets `review_required` (reason starts with `Low turnout:`, audited as `review_flagged`) and writes no absences when all of these hold:
  - the register was not submitted;
  - every record on the session comes from student face check-in;
  - fewer than `low_turnout_review_percentage` % of the enrolled students have a record. Students on approved leave without a record aren't counted.

  It is resolved by submitting the register, by an admin keeping the session (`clear-review`; it is not flagged again), or by cancelling it as not held. After the first two, the next run adds the absences. Submitting the register never clears a calendar review flag.
- **Concurrency:** the whole run holds `pg_try_advisory_lock` on a dedicated connection that is released in `finally`. A concurrent run returns `skipped`. A `job_runs` row is written only when the lock was acquired or the run failed.
- **Scheduler:** runs every 10 minutes, with the first run 30 seconds after startup. It starts only if both `RUN_SCHEDULER` and `ENABLE_AUTO_ABSENT_SCHEDULER` are true. Because each run catches up and is idempotent, it suits a server that isn't on all the time.
- **Manual trigger:** `POST /auto-absent/trigger {date?}` is admin-only, and the date must lie inside an active term, at most 30 days back.

## 7. Metrics (`attendance_metrics`): the only percentage implementation
- **Window:** `[max(term.start, enrollment_start), min(term.end, today)]`. The term is the reporting term unless the request passes `term_id`.
- **Countable record:** linked to a session that is `held` and inside the window, with `excluded_from_metrics = false` and status present, late or absent. Records marked `excused` or `cancelled` are never countable, and neither are records with no session.
- `attended` = present, plus late when `late_counts_as_attended`. `considered` = all countable records.
- **Per subject:** `attended / considered`. **Overall:** `Σattended / Σconsidered`, weighted by session, never an average of subject percentages. When `considered = 0`, `percentage` is `null` (shown as "—"), never 0 and never NaN.
- **Eligibility** is decided per subject, as `attended/considered ≥ minimum` on the exact fraction (no rounding up). Overall `eligible` = every subject that has data is eligible; it is `null` when there is no data. `eligibility_provisional = unrecorded > 0`.
- The band comes from policy bands applied to the exact percentage. Rounding (2 decimals) is for display only.
- **Streaks:** consecutive class days on which every countable record was attended. Days with no class are neutral.
- **Day statuses:** `present`, `absent`, `partial`, `excused`, `cancelled`, `unrecorded`, `holiday`, `weekly_off`, `exam`, `between_terms`, `no_class`, `future`. They use exactly the same countable definition as the percentages. A session that hasn't reached `end + grace` is neutral; a day containing only such sessions is `future`.
- **API shape:** the legacy numeric fields (`percentage_present`, `attendance_rate`, `total_classes`, …) stay numbers, set to 0 when there is no data. New fields sit alongside them: `percentage` (null-able), `has_data`, `considered`, `attended`, `excused`, `unrecorded`, `eligible`, `eligibility_provisional`, `band`, `term`, `term_state`.

## 8. Legacy data (migration `o20261018_class_sessions`)
- All 3,399 pre-redesign records were linked to sessions. No record was deleted and no status was changed.
- Records excluded from metrics, with their reasons:
  - `legacy_unheld_session` (3,070): fabricated auto-absences in sessions nobody held;
  - `before_enrollment` (35);
  - `recorded_before_class` (22).

  An admin can toggle any exclusion with `PATCH /attendance/records/{id}/metrics-exclusion`, which requires a reason and is audited.
- Sessions before `tracking_start_date` are legacy. They are never finalized and never listed as unrecorded.

## 9. Integrity and permissions
- **Attendance is a protected record:**
  - the `student_id` and `subject_id` foreign keys use RESTRICT;
  - deleting a student, teacher or admin deactivates `users.is_active`;
  - a removed student is on no register, left out of student lists and totals, and can be restored into the class they were in;
  - a removed teacher is left out of the teacher list and gets no new classes there; the classes they had stay assigned to them until the office unassigns them, and they can be restored;
  - deleting a faculty or subject returns 409 while anything references it;
  - deleting a schedule that has sessions deactivates it instead;
  - calendar events are soft-deleted (`is_active = false`).
- **Timetable integrity:**
  - end time must be after start time (DB CHECK);
  - no overlapping active slots for the same cohort, classroom or teacher on the same weekday of the same term, checked by `find_schedule_conflicts` in `routes/schedules.py`.
- **Each term has its own timetable** (`class_schedules.term_id`, never changed after creation). A new term starts empty: until it gets a timetable it has no classes.
  - The *timetable in use* (`get_timetable_term`) is the current term's, else the next term's, else the most recent one's. Lists and new slots default to it.
  - Slots can't be added to a term that has ended.
  - `services/timetable.py` copies a term's active slots into another term. Slots that clash with something already there (class, classroom or teacher) are skipped and reported, so copying twice adds nothing. A teacher whose account is deactivated is left off.
  - Who teaches a class comes from the timetable of the term the date belongs to. A teacher sees the students of the cohorts they teach in the current term; between terms, of the term that just ended and the next one (`teaching_term_ids`). Older timetables give no access.
- **Students** can edit only their contact fields. Faculty, semester, year, batch, student ID and `enrolled_on` are admin-only, and changing faculty or semester moves the student from today (§3a).
- **Guards** come from `app/api/dependencies.py`: `role_of`, `has_role` ("teacher" also matches the `faculty` role), `require_roles`, `require_teacher_or_admin`, `require_debug_admin`, `resolve_student_scope`. Students read only their own data; teachers read only cohorts they teach; admins read everything. A test (`tests/test_route_guards.py`) fails if a write endpoint lacks auth. Debug and face-testing routes require admin and `DEBUG`.
- **Admin permissions** (`app/core/permissions.py`, stored in `admins.permissions`). Every admin can read the whole admin portal (except applications, leave requests, fees, library loans, hostels, staff records and salaries, administrators and the change log); what they can change depends on their permissions:

  | Permission | Allows |
  |---|---|
  | `manage_students` | Students, their notes and face registration, their guardians, the password reset of both |
  | `manage_admissions` | Admission rounds, seeing and deciding on applications, enrolling the accepted |
  | `manage_teachers` | Teachers, their class assignments, their password reset |
  | `manage_academics` | Faculties, subjects, timetables, terms, calendar events |
  | `manage_attendance` | Registers, corrections, exclusions, cancelling and make-ups, automatic absences |
  | `manage_leave` | Reading and deciding on leave requests |
  | `manage_results` | Entering, publishing and sending back marks; grading rules |
  | `manage_exams` | Exam timetable, exam rooms, deciding who may sit |
  | `manage_fees` | Seeing and setting fees, charging classes, payments, discounts |
  | `manage_library` | The catalogue, lending and returns, who has which book, library rules |
  | `manage_hostel` | Hostels and rooms, who lives where, charging hostel fees |
  | `manage_hr` | Seeing and changing staff records, contracts, salaries and paid leave; recording leave of staff |
  | `manage_settings` | Attendance policy and bands, face policy, the university's name and logo |
  | `send_notifications` | Sending and deleting notifications |
  | `view_audit_log` | Reading the change log |
  | `manage_admins` | Reading and changing administrators, and resetting their password |

  - A missing permission is 403 `permission_required`. Changes apply to the next request.
  - Nobody can change their own permissions or deactivate themselves, so someone who can manage administrators always remains.
  - Teachers aren't affected: they still change only the classes they teach.
- Never compare a `UserRole` enum with a string; use `has_role`.

## 10. Results and grading (`grading`, `results`)
- **One result sheet per class, subject and term.** A class that is in the term's timetable has a sheet; the row is created when the first marks are saved. `services/results.py` is the only writer.
- **Steps:** `draft` → `submitted` → `published`. `not_started` means no row yet.
  - The class's teachers in that term's timetable enter and submit marks, also after the term ended. An admin with `manage_results` can do the same, and publishes or sends back (with a reason). Other admins can only look.
  - Marks change only in `draft` (409 `sheet_locked` otherwise). Sending back a published sheet hides it from students until it is published again.
  - Submitting needs complete marks for every student of the class: internal marks, and final marks or "absent" (409 `marks_missing`). Terms that haven't started are refused.
- **Who is on the sheet:** the class as it was on the last day of the term (today while it runs), the students retaking the subject with it (§10a), plus anyone who already has marks. Promotion doesn't change it (§3a).
- **Grading rules** (setting `grading_rules`): maximum internal and final marks, the share of *each* part needed to pass, and the scale. The defaults are a common 4.0 scale (40 internal + 60 final; 40% of each part; A 90, A- 80, B+ 70, B 60, B- 50, F), not an official one.
  - A scale has unique letters and falling percentages and points. Its last grade starts at 0%, earns 0 points and is the failing grade.
  - The letter is decided on the exact percentage; only the shown number is rounded. Below the share in either part, or absent from the final = the failing grade.
  - **Published grades don't change.** The first publication copies the rules and the subject's credits onto the sheet, and later corrections of that sheet still use them. New rules apply to sheets never published. If a maximum was lowered below marks already entered, submitting is refused (`marks_too_high`).
- **GPA of a term** = Σ(points × credits) / Σ credits over the published subjects; failed subjects count as 0. It is provisional while `unpublished_subjects` > 0.
- **Students** see only their own published results.
- A subject or faculty with result sheets, or a student with marks, can't be hard-deleted.

## 10a. Retakes, CGPA and transcripts (`retakes`, `results.student_record`)
- **A failed subject stays "to pass"** until the student has a published passing result in it, in any term.
- **A retake** (`subject_retakes`, `manage_results`) puts the student on the result sheet of another class that has the subject in the timetable of the current or an upcoming term. They need full new marks; the sheet shows their internal marks from last time as a hint.
  - Refused when the subject isn't "to pass" (`retake_not_needed`), when the class is the student's own (`already_in_class`: repeaters are graded with their class anyway), when its marks were already submitted (`sheet_locked`), or twice in one term (`already_registered`). Graduates can retake.
  - It can be cancelled until marks are entered (`has_marks`).
  - **Attendance isn't required for a retake.** The student is not on that class's register, can't check in to it and gets no automatic absences there.
- **CGPA** = Σ(points × credits) / Σ credits over the *best* attempt at each subject (the later one when equal). A subject never passed counts as 0. Credits earned use the same attempts.
- A term's results and GPA never change because of a retake. A retake counts in the GPA of the term it was sat in, shown under the class the student was in then.
- **Transcript:** every published attempt with the term GPAs and the CGPA. The student's own copy says "Unofficial copy".

## 10b. Exams (`exams`)
- **One final exam per class, subject and term** (the same class key as a result sheet). `services/exams.py` is the only writer.
- **When:** inside the term's exam period (`exam_week_start` to `exam_week_end`, which must be set), not in the past, not during a holiday that covers the class, and not while the same class sits another exam. A weekly off-day is allowed. Once an exam has started it can't be changed or removed (`exam_over`).
- **Rooms** (`exam_rooms`) have a number of exam seats. Exams at overlapping times can share a room; seats never clash.
  - Each room of an exam can have one invigilator, who can't be in two rooms at the same time. Two exams sharing a room can share its invigilator.
  - A room that exams use can't be deleted, only turned off. Its seats can't go below a seat already given for an upcoming exam.
- **Seats** are given when the exam is saved: by student number, filling the rooms in name order. If the rooms are too small, nothing is saved (`not_enough_seats`).
  - Saving again keeps every seat that is still possible. Students who join later have no seat until an admin gives seats again.
  - The students are the class on the day of the exam (today before that) plus those retaking the subject with it (§10a). Before the term starts the class isn't known, so seats are given after that.
- **Who may sit** is worked out when asked, in this order:
  1. an administrator's decision for that student and exam (`exam_decisions`, with a reason the student sees);
  2. a retake: always;
  3. the attendance in that subject (§7 `eligible`); no recorded attendance never bars anyone.

  Students who may not sit keep their seat, so a later decision changes nothing else. The marks sheet doesn't check this: staff enter "absent" for them.
- **Draft → published.** Publishing covers a term, or one faculty or semester of it. Students and teachers see published exams only; later changes show at once.
  - Students get a notification when exams are published, when a published exam moves to another time and when it is removed. Room changes and teachers aren't notified.
- **Teachers** see the exams of the classes they teach in full. An invigilator sees only the students in their room and whether each may sit, not why.
- **Clashes:** a retake can put a student in two exams at once. That is allowed and shown on both exams.

## 11. Course materials (`materials`)
- **A material is a file or a link for one class** (term, faculty, semester, subject). `services/materials.py` is the only writer of `course_materials` and of the files in `UPLOAD_DIR/materials`.
- **Who adds, changes and deletes:** teachers with a slot of that class in that term's timetable (all of them, not only the one who added it), and admins with `manage_academics`.
  - Teachers can do so until the term is over; between terms, the term that just ended is still open (`teaching_term_ids`). After that it is read-only for them. An admin always can.
  - The materials of a coming term can be prepared. Students see them from the day the term starts.
- **Which students see them:** those who were in the class at any time during that term (§3a), also after they moved on, and those retaking the subject with it (§10a; only that subject). Other staff can't open them, except admins.
- **Files:** only the types in `FILE_TYPES` (documents, pictures, audio, video, zip; no programs or web pages), not empty, at most `MAX_FILE_SIZE`. They are stored under a random name and only sent after the check above, always as a download. A file can't be replaced: delete it and add the new one.
- **Links** must be full `http` or `https` addresses.
- At most 200 materials per class. Nobody is notified of new ones. Changes are in the change log.
- A subject or faculty with materials can't be deleted.

## 12. Assignments (`assignments`)
- **An assignment is set for one class** (term, faculty, semester, subject). `services/assignments.py` is the only writer of the `assignment*` tables and of the files in `UPLOAD_DIR/assignments`. Who may set, change and mark, which students see it and which file types are allowed: the same as for materials (§11, `class_content.py`).
- **Due time** is campus time, in the future when it is set or changed, and within the term. The due minute itself still counts. With `allow_late`, work is accepted until the term ends and shown as late; without it, it is refused after the due time.
- **Marks:** `max_marks` up to 1,000, or none for feedback only. It can't be changed so that a mark already given no longer fits. Marks here are separate from result sheets (§10); nothing is copied.
- **Handing in:** a text (at most 20,000 characters), up to 5 files (together at most `MAX_FILE_SIZE`), or both. Handing in again replaces the earlier work and its time, so it can become late. It is refused before the term starts, after it ends and once the work is marked.
- **Marking:** the student sees marks and feedback at once, and the work is locked. "Take the mark back" removes them and opens it again. Work that wasn't handed in here (on paper) can be marked too. If the student handed in again after the teacher opened the work, the mark is refused (`submission_changed`).
- **Notifications:** the class and those retaking the subject are told about a new assignment and a changed due time, and a student about the first mark. Nothing is sent for a term that hasn't started, or for a corrected mark.
- At most 100 assignments per class. One with handed-in work or marks can't be deleted, and neither can its subject or faculty.
- Assignments and marks are in the change log; what students hand in is not.

## 13. Fees (`fees`)
- **Cohort records fees; it doesn't take payments.** `services/fees.py` is the only writer of `fees`, `fee_charges` and `fee_payments`. Everything needs `manage_fees`, reading too; a student sees only their own account.
- **A fee is set for a class** (faculty and semester) in a term: name, amount, due date. One form can add it to many classes; semesters a faculty doesn't have are left out. Two fees of a class can't share a name. Setting a fee charges nobody.
- **Charging a class** charges every active student in it today (in a finished term: on its last day) who isn't charged with that fee yet. Doing it again only reaches newcomers. It isn't possible before the term starts, because students move to their next semester only then.
- **After charging,** only the due date can change, and that moves it for everyone charged. For anything else the charges are taken back first, with a reason. A fee with charges can't be deleted, and neither can a faculty with fees.
- **One student:** the office can add a charge, or a discount with its reason (a scholarship). Both can be cancelled. A class fee can't be cancelled for one student; give a discount instead, or the next charging would bring it back.
- **Balance** = charges − discounts − payments, without cancelled ones. A payment isn't tied to one fee: discounts and payments cover the oldest due date first. **Overdue** is what is still open of fees due before today; the due day itself is in time. A negative balance is credit, used for later fees.
- **A payment** has an amount, a method (cash, bank, online, cheque, other), an optional reference, and a date that isn't in the future. Receipts are numbered 1, 2, 3… without gaps, and a number is never used again. More than is owed (also for a discount) needs a second yes (`more_than_owed`). A form sent twice (`request_id`) records one payment.
- **Nothing is deleted or rewritten.** A wrong payment is cancelled with a reason and its receipt then says so. Money given back to a student has no entry of its own.
- **Moving class, graduating or leaving** doesn't change what a student owes; they stay on the list.
- **Notifications** go to each student concerned: charged, due date changed, charges taken back, a discount, a payment, a cancellation (with the reason).
- **Change log:** fees, payments and entries for one student; charging a class or taking it back is one entry about the fee. Fees don't affect attendance, exams or results.

## 14. Guardians (`guardians`)
- **A guardian is a parent or another person who may look at a student's records and change nothing.** They have their own role, `guardian`, and see: the student's attendance (the same numbers as the student, and each held class with its status), published results, and fees with receipts. They don't see leave requests and their reasons, notes, photos, face data, assignments or teachers' feedback.
- **Closed by default.** `get_current_user` refuses guardians, so every endpoint is closed to them unless it uses `get_current_guardian` (`/guardian/*`, read-only except for their own email switch) or `get_signed_in_user` (their own sign-in). `tests/test_guardians.py` holds the full list of what they can reach; adding to it is a decision, not a fix.
- **Only the office links them** (`manage_students`), with a name, an email and the relation. `services/guardians.py` is the only writer of `guardian_links`. A student may have several guardians and a guardian several students. Another student, or one they are no longer linked to, is a 404.
- **The account** is made with the first link. The office gets a link (14 days, shown once) with which the guardian chooses a password, and can make a new one, which ends the earlier ones. While email is on the guardian is emailed a link too, so the office confirms the address first; the email doesn't name the student, in case it is wrong. An email that already belongs to a guardian must be confirmed (`guardian_exists`), so that a typing mistake doesn't show one family another's records. The email of a student or of staff can't be used.
- **Removing** a guardian from a student works at once. Without any student left, the account is switched off and signed out. Added again, it needs a new password.
- **A removed student** disappears from the guardian's list and can't get new guardians. A graduate stays.
- **Evening email** (while email is on): at most one a day, after 18:00 (`GUARDIAN_EMAIL_HOUR`), and only with news: classes missed (once the class is finalized; not excused ones), subjects whose results were published (without marks), new fees, fees due in 3 days and fees that became overdue yesterday, with what is still unpaid. Nothing is told twice. Each guardian can switch it off for each student under My account; that is the only thing they can change.
- **Students see who can see them** on their profile. Whether an adult student has to agree first is up to the university; Cohort doesn't ask for it.
- **Change log:** adding and removing a guardian, every new password link, and switching the email on or off.

## 15. Admissions (`admissions`)
- **People apply on the website without an account.** `services/admissions.py` is the only writer of `admission_rounds`, `admission_places`, `applications` and `application_files`. The office needs `manage_admissions`, for reading too.
- **A round** has a name, a first and last day to apply (both included), the day classes start, and the faculties people can choose, each with a number of seats or no limit. Several rounds can be open at once. A faculty somebody applied to can't be taken out of the round, and a round with applications can't be deleted; close it by changing its last day.
- **Applying** needs the applicant's details, 1 to 4 documents (PDF, JPG or PNG, 5 MB each, checked by content and not only by name), a photo that passes the same check as the office's student photo, and their agreement that the university uses it all to decide. One person can apply to several rounds, but only once in each (by email), unless they withdrew.
- **The reference** (10 random characters) is shown once, and emailed while email is on. With the email it opens the status page, where the applicant reads the decision and the office's note, and can withdraw until they are rejected or enrolled.
- **Limits per address and hour:** 40 tries to apply and 30 failed look-ups. The addresses are deleted after a day.
- **Deciding:** accepted, waiting list or rejected (needs a note). It can be changed until the person is enrolled or withdraws. Accepted and enrolled people take a seat. Accepting more than the seats needs a second yes (`no_seats_left`). Nobody moves up from the waiting list by itself. While email is on, the applicant gets the decision and the note by email 10 minutes later, so a wrong click can be corrected first; only the last decision is sent, and a repeated one isn't.
- **Enrolling** an accepted applicant makes a student with what they filled in: first semester, the next student ID, batch and `enrolled_on` from the day classes start, the guardian's phone as emergency contact, and the photo as the office's photo (checked again). The office gets a link (14 days, shown once) with which the student chooses a password; while email is on the student is emailed one too. An email that already has an account is refused (`email_in_use`). Until classes start the student can sign in, isn't on registers and isn't promoted (§3b).
- **Change log:** rounds, seats, decisions, enrolments and withdrawals (by "Applicant"). Applying itself isn't logged, so the change log holds no copy of the personal data.

## 16. Library (`library`)
- **A book is a title; what is lent is a copy with a number on it.** `services/library.py` is the only writer of `books`, `book_copies` and `book_loans`. The office needs `manage_library`, also to see who has what. Every student, teacher and admin sees the catalogue; borrowers see their own loans.
- **Copies** get the next free number (`000001`…) or keep the number or barcode they already have. A number belongs to one copy for good, in any capitals. An ISBN must be valid and belongs to one book. A copy is held, lost or withdrawn; lost and withdrawn ones can be put back. What was ever lent stays on record, so only books and copies nobody borrowed can be deleted. Students and teachers don't see a book without a held copy.
- **Lending** is for active students who haven't graduated, and active teachers. It is refused when the copy is lent or not held, when the person has an overdue book, or when they have as many books as they may.
- **Rules** (setting `library_rules`): a student may have 4 books for 14 days, a teacher 10 for 60 days, 2 renewals, a fine of Rs. 5 a day and at most Rs. 500 for a book. New days count from the next loan or renewal; the fine also counts for books already late.
- **Renewing** gives a full new period from today. The borrower or the office can do it, but not when the book is overdue, no renewals are left, or it would give no more time.
- **Late** starts the day after the due date; every calendar day counts, holidays too. When a student returns a late book, the office charges the fine or writes why not (`fine_due`). The fine goes on the fee account (§13) through `fees.add_charge`, due in 14 days; the librarian doesn't need `manage_fees`. If the fees office cancels it, the library shows no fine. Teachers have no fee account and are never fined.
- **Lost:** the loan is closed, the copy is marked lost, and a student can be charged an amount (the book's price is suggested). A late fine isn't added.
- **Reminders** are sent once from two days before the due date and once when it has passed, by the scheduler; a renewal starts them again.
- **Change log:** books, copies and the rules. A loan isn't logged; it says itself who lent it and who took it back.

## 17. Hostels (`hostel`)
- **A hostel has rooms, a room has beds, and a student has a place in a room.** `services/hostel.py` is the only writer of the `hostel*` tables. Everything needs `manage_hostel`, reading too; a student sees only their own places. Beds have no numbers.
- **Who a hostel is for** (women, men, everyone) is only shown to the office, because Cohort doesn't store gender.
- **Rooms:** a number once per hostel in any capitals, 1 to 50 beds, a fee per student and month or none. A room can't get fewer beds than are taken, or go out of use while somebody has a bed there. A room somebody had a place in can't be deleted, only taken out of use; a hostel can be deleted when it has no rooms and no charged month.
- **Giving a place** is for active students who haven't graduated and have no place. The day they move in may be up to a year away, but the bed is taken from the moment it is given. Two people can't get the last bed: the room is locked.
- **Moving** ends the old place and begins a new one on the same day, today or earlier. On the day they moved in, or before it, moving only corrects the room.
- **Moving out** is recorded on the day itself or later, never ahead. A place that hasn't begun is deleted instead. Whoever graduates or is deactivated keeps the bed until the office moves them out; the list marks them.
- **Fees** are charged by hand for one hostel and month: one of the last 12, this one or the next. They go on the fee account (§13) through `fees.charge_students`; the hostel office doesn't need `manage_fees`.
  - Everyone who lives there during the month pays the full fee of the room they lived in last. There are no part months; the fees office gives a discount instead. Moving out on the 1st costs nothing for that month.
  - A student is charged once a month, whichever hostels they lived in. Charging a month again reaches only those who weren't charged. A charge the fees office cancelled isn't made again.
  - Taking a month back needs a reason and cancels all its charges; payments stay as credit. It can then be charged again.
  - A room's new fee counts from the next charging.
- **Notifications** go to the student for a new place, a move, moving out, and fees charged or taken back.
- **Change log:** hostels, rooms, places, and one entry for each charged month.

## 18. Staff and salaries (`hr`, `payroll`, `leave_balance`)
- **Everything needs `manage_hr`, reading too.** Teachers and admins see only their own record, without the office's note on a contract. `hr.py` is the only writer of `staff` and `staff_contracts`, `payroll.py` of `pay_runs`, `pay_extras` and `payslips`.
- **A staff record** belongs to a teacher's or admin's account, or to a named person without one (a guard, a cleaner). Its number is unique in any capitals. All active teachers can be added at once, with their teacher ID as the number.
  - A person without an account can be connected to one later. Their leave then belongs to the teacher. This can't be undone, and is refused when both sides already have leave.
  - A record can be deleted only without payslips, one-off pay and leave.
  - The photo of staff is only for the ID card (§19). No face is looked for or analysed in it.
- **Contracts** are `permanent`, `fixed_term` (needs a last day) or `part_time`, with a job, a basic salary a month, and fixed allowances and deductions a month.
  - A person's contracts never overlap. A new one ends the running one the day before; deleting it doesn't open the earlier one again.
  - Once a finished month used a contract, its kind, first day and pay can't change and it can't be deleted. A raise is a new contract.
  - Whether somebody works here follows from the contracts: `working`, `starting`, `left` or `no_contract`. Somebody leaves by getting a last day; their login must be switched off separately.
- **Paid leave** is a number of days for each type and calendar year, the same for everybody (setting `leave_allowance`): sick 12, family 12, official work without limit, other 0.
  - Only days the university is open count: no weekly days off, and no full-day holidays for the whole university.
  - Approved leave uses up the days in order of date; the days after that are unpaid. Nothing is stored, so changing the allowance counts for the whole year, but not for finished payslips.
- **A month of salaries** is this month or one of the last 12, once each.
  - **Draft:** calculated from contracts and leave each time it is opened. One-off pay (a bonus, a correction) can be added for one person and only here.
  - **Pay:** basic salary and items of the contract. A contract that covers part of the month pays its share of the calendar days. Each unpaid day costs the basic salary divided by the working days of the month, never more than the basic salary earned.
  - **Finishing** writes the payslips as they are that day: later changes to the person, contract or leave don't touch them. It is refused when somebody would get less than nothing, or when the total isn't the one on the admin's screen any more. Everybody with an account is told, without amounts.
  - **Opening again** deletes the payslips and is possible until the month is marked as paid. The paid day can be taken back. Afterwards mistakes are corrected with one-off pay in the next month.
  - The bank list (CSV) has the accounts and amounts of a finished month.
- **No tax.** Cohort doesn't calculate income tax or social security; the office enters them as deductions.
- **Change log:** records, contracts, months and one-off pay. Salaries, amounts, bank accounts, PAN, addresses and emergency contacts are logged only as "changed".

## 19. The university and ID cards (`university`, `id_cards`)
- **The university's name, address, contact details and logo** are printed on receipts, payslips, transcripts, exam documents and ID cards. An empty field isn't printed. They are public, and an admin with `manage_settings` changes them. The logo is read as a PNG, JPG or WebP and saved anew as a small PNG; SVG is refused, because it can contain scripts.
- **ID cards** are made for printing, for students (`manage_students`: a class or one student) and staff (`manage_hr`: everybody or one person).
  - **Who gets one:** students who aren't removed or graduated, and staff with a contract that is running or starts later. Both need a photo; the page names those without one.
  - **Valid until** is chosen when printing (suggested: a year from today). A staff card ends with the person's last contract if that is earlier.
  - The QR code holds only the student ID or staff number. It proves nothing by itself: anybody can make one, so the photo has to be compared.
  - Cohort keeps no list of printed, lost or replaced cards.
