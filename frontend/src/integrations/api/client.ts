/* eslint-disable @typescript-eslint/no-explicit-any */
import {
  Attendance,
  AttendanceFilters,
  AttendanceSummary,
  Faculty,
  Student,
  StudentCreateData,
  Subject,
  AuthResponse,
  User,
  RegisterData,
} from './types';
import { SESSION_ENDED_EVENT, clearAuthToken, getAuthToken, setAuthToken, tokenExpiry } from '@/lib/authToken';

// Vite dev server proxies "/api" to FastAPI at http://127.0.0.1:8000
const API_BASE = '/api';

// ============================================================================
// API contract v1 (Phase 4) — shared types. Backend is authoritative for every
// rule (windows, eligibility, bands, percentages); the client only displays.
// ============================================================================

export type TermState = 'active' | 'between_terms' | 'no_terms';
export type TermLifecycleState = 'current' | 'upcoming' | 'past' | 'inactive';
export type SessionStatus = 'scheduled' | 'held' | 'cancelled';
export type SessionKind = 'regular' | 'makeup';
export type RecordStatus = 'present' | 'late' | 'absent' | 'excused';
export type AttendanceSource = 'teacher' | 'admin' | 'student_face' | 'system_auto' | 'legacy';
export type DayStatus = 'instructional' | 'holiday' | 'weekly_off' | 'exam' | 'between_terms';
export type CheckinWindowState = 'not_open' | 'open' | 'closed';
export type RecordOutcome = 'created' | 'updated' | 'unchanged';

export interface TermSummary {
  id: number;
  name: string;
  start_date: string;
  end_date: string;
  exam_week_start?: string | null;
  exam_week_end?: string | null;
}

/** A policy band, half-open `[min, max)`; `max` is null for the top band. */
export interface AttendanceBand {
  name: string;
  label: string;
  min: number;
  max: number | null;
  color?: string;
}

/** `GET /system-settings/attendance-policy`. */
export interface AttendancePolicy {
  minimum_percentage: number;
  late_counts_as_attended: boolean;
  checkin_opens_minutes_before: number;
  late_after_minutes: number;
  checkin_closes_after_minutes: number;
  finalize_grace_minutes: number;
  teacher_edit_window_days: number;
  weekly_off_days: string[];
  /** Sorted by `min` descending (best band first). */
  bands: AttendanceBand[];
  term_state: TermState;
  current_term: TermSummary | null;
}

/**
 * Metrics block (DOMAIN_RULES §13.12). New fields are optional so legacy
 * responses still type-check; prefer `percentage`/`has_data` over the legacy
 * numeric fields (which are 0 when there is no data).
 */
export interface MetricsBlock {
  percentage?: number | null;
  has_data?: boolean;
  considered?: number;
  attended?: number;
  present?: number;
  late?: number;
  absent?: number;
  excused?: number;
  unrecorded?: number;
  cancelled_sessions?: number;
  eligible?: boolean | null;
  eligibility_provisional?: boolean;
  band?: string | null;
  band_label?: string | null;
  term?: TermSummary | null;
  term_state?: TermState;
  // legacy numeric fields (never null)
  percentage_present?: number;
  attendance_rate?: number;
  attendance_percentage?: number;
  total_classes?: number;
}

export interface ClassSessionInfo {
  id: number;
  session_date?: string;
  start_time: string;
  end_time: string;
  subject_id?: number;
  subject_name?: string;
  subject_code?: string;
  faculty_id?: number;
  faculty_name?: string;
  semester?: number;
  teacher_id?: number | null;
  teacher_name?: string | null;
  status: SessionStatus;
  kind?: SessionKind;
  cancelled?: boolean;
  cancellation_reason?: string | null;
  submitted_at?: string | null;
  finalized_at?: string | null;
  attendance_taken_at?: string | null;
  review_required?: boolean;
  review_reason?: string | null;
  roster_size?: number;
  recorded_count?: number;
}

export interface UnrecordedSession extends ClassSessionInfo {
  session_date: string;
  age_days: number;
}

/** `GET /notifications/email-status` */
export interface CalendarSettings {
  default_view: 'month' | 'week' | 'day';
  start_week_on: 'sunday' | 'monday';
}

export interface EmailStatus {
  enabled: boolean;
  waiting: number;
  sent_last_24h: number;
  failed_last_24h: number;
}

/** An administrator (`/admins/`). */
export interface AdminAccount {
  id: number;
  user_id: number;
  admin_id: string;
  name: string;
  department: string | null;
  permissions: string[];
  user: { id: number; email: string; is_active: boolean };
}

/** One-time link with which a new person chooses their password; null when none was made. */
export interface AccountSetup {
  setup_url: string | null;
  link_expires_at: string | null;
}

/** One row of the change log (`GET /audit-log`). */
export interface AuditEntry {
  id: number;
  created_at: string;
  actor_user_id: number | null;
  actor_name: string;
  actor_role: string | null;
  action: string;
  entity_type: string;
  entity_id: number | null;
  summary: string;
  /** A side is missing when there was none (added/deleted) or it wasn't known. */
  changes: Record<string, { old?: unknown; new?: unknown }> | null;
}

export interface AuditPage {
  items: AuditEntry[];
  /** Pass as `before_id` for the next (older) page. */
  next_before_id: number | null;
  /** Names for the ids used in `changes`: `{ faculty_id: { "3": "Science" } }`. */
  names: Record<string, Record<string, string>>;
}

export interface UnrecordedSessionsResponse {
  sessions: UnrecordedSession[];
  schedules_without_teacher: number;
  /** True number of matching sessions (the page may hold fewer). */
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface SessionListFilters {
  date?: string;
  faculty_id?: number;
  semester?: number;
  subject_id?: number;
}

export interface RegisterStudent {
  student_id: number;
  student_number: string;
  name: string;
  /** `null` = not marked (never defaulted to absent). */
  status: RecordStatus | null;
  source: AttendanceSource | null;
  record_id: number | null;
  excluded_from_metrics: boolean;
  /** On approved leave that day: an absence is recorded as excused. */
  on_leave?: boolean;
}

export interface SessionRegister {
  session: ClassSessionInfo;
  students: RegisterStudent[];
}

export interface RegisterEntry {
  student_id: number;
  status: RecordStatus;
  reason?: string;
}

export interface RegisterSubmitOptions {
  /** Batch-level reason, applied by the server to entries that need one (§13.8). */
  reason?: string;
  /** Confirms a past, still-`scheduled` session was actually held (§13.3). */
  confirm_held?: boolean;
  /** Explicit teacher/admin absent write for everyone still unmarked (§13.4). */
  mark_remaining_absent?: boolean;
}

export interface RegisterSubmission extends RegisterSubmitOptions {
  entries: RegisterEntry[];
}

export interface RegisterResultRow {
  student_id: number;
  status: RecordStatus;
  outcome: RecordOutcome;
  record_id?: number | null;
}

export interface RegisterResult {
  success?: boolean;
  message?: string;
  session_id?: number;
  session_status?: SessionStatus;
  submitted?: boolean;
  results?: RegisterResultRow[];
  created?: number;
  updated?: number;
  unchanged?: number;
  unchanged_records?: number;
  [key: string]: unknown;
}

/** Body for `POST /attendance` (admin single-record write). */
export interface SingleRecordInput {
  student_id: number;
  subject_id: number;
  date: string;
  status: RecordStatus;
  session_id?: number;
  start_time?: string;
  reason?: string;
  /** Required (409 `confirm_held`) when the session is past and still `scheduled`. */
  confirm_held?: boolean;
}

export interface MakeupSessionInput {
  subject_id: number;
  faculty_id: number;
  semester: number;
  session_date: string;
  start_time: string;
  end_time: string;
  teacher_id?: number | null;
  reason: string;
}

export interface AttendanceAuditEntry {
  action: string;
  old_status: string | null;
  new_status: string | null;
  old_source: string | null;
  new_source: string | null;
  changed_by: number | null;
  changed_by_name: string | null;
  changed_at: string;
  reason: string | null;
}

export interface SemesterConfig {
  id: number;
  semester_number?: number | null;
  academic_year: number;
  semester_name: string;
  start_date: string;
  end_date: string;
  total_weeks?: number | null;
  exam_week_start?: string | null;
  exam_week_end?: string | null;
  /** Computed from dates by the server (the stored flag is not authoritative). */
  is_current: boolean;
  is_active: boolean;
  state?: TermLifecycleState;
  /** Active timetable slots, and whether this is the timetable in use (term list only). */
  timetable_slots?: number;
  timetable_in_use?: boolean;
  created_at?: string;
  updated_at?: string;
  created_by?: number | null;
}

/** Something to set up before classes stop (`GET /admin/semester-config/readiness`). */
export interface TermReadinessItem {
  /** `no_timetable`: `term` has no classes. `faculties_without_timetable`: only some faculties have. `no_term`: nothing follows `term`. */
  issue: 'no_term' | 'no_timetable' | 'faculties_without_timetable';
  /** Null when there has never been a term. */
  term: TermSummary | null;
  /** Days until `term` ends (`no_term`) or starts (the others); negative once it has. */
  days: number | null;
  /** `faculties_without_timetable` only: how many, and the names of the first few. */
  faculty_count?: number;
  faculty_names?: string[];
}

export interface TimetableCopyResult {
  from_term_id: number;
  to_term_id: number;
  found: number;
  copied: number;
  copied_without_teacher: number;
  skipped: number;
  /** At most 50. */
  skipped_slots: { schedule_id: number; clash: 'class' | 'classroom' | 'teacher' }[];
}

export interface SemesterConfigInput {
  semester_number?: number | null;
  academic_year: number;
  semester_name: string;
  start_date: string;
  end_date: string;
  total_weeks?: number | null;
  exam_week_start?: string | null;
  exam_week_end?: string | null;
  is_active?: boolean;
}

export type SemesterConfigUpdate = Partial<SemesterConfigInput>;

export interface CurrentTermResult {
  term: SemesterConfig | null;
  term_state: TermState;
}

export interface JobRun {
  id: number;
  job_name: string;
  started_at: string;
  finished_at: string | null;
  status: 'success' | 'failed' | 'skipped' | string;
  triggered_by?: number | null;
  triggered_by_name?: string | null;
  params?: Record<string, unknown> | null;
  result?: Record<string, unknown> | null;
  error?: string | null;
}

export interface AutoAbsentTriggerResult {
  success: boolean;
  message: string;
  records_created: number;
  expired_classes_processed?: number | null;
  students_already_marked?: number | null;
  timestamp: string;
  sessions_materialized?: number;
  sessions_finalized?: number;
  unrecorded_sessions?: number;
  job_run_id?: number | null;
  skipped?: string;
  [key: string]: unknown;
}

export interface AutoAbsentStatus {
  auto_absent_enabled?: boolean;
  current_time?: string;
  in_schedule_window?: boolean;
  schedule_window?: string;
  expired_classes_ready_to_process?: number;
  next_scheduled_run?: string | null;
  notes?: string | string[];
  unrecorded_sessions?: number;
  last_run?: JobRun | null;
  [key: string]: unknown;
}

export interface CheckinWindow {
  /** ISO local date-times. */
  opens_at: string;
  late_after: string;
  closes_at: string;
  state: CheckinWindowState;
}

export interface StudentTodayClass {
  id: number;
  schedule_id?: number | null;
  subject_id: number;
  subject_name: string;
  subject_code: string;
  faculty_id?: number;
  faculty_name?: string;
  day_of_week?: string;
  start_time: string;
  end_time: string;
  semester?: number;
  academic_year?: number;
  classroom?: string | null;
  instructor_name?: string | null;
  is_active?: boolean;
  notes?: string | null;
  duration_minutes?: number;
  time_slot_display?: string;
  is_cancelled?: boolean;
  cancellation_reason?: string | null;
  session_id?: number | null;
  session_status?: SessionStatus | null;
  my_status?: RecordStatus | null;
  checkin_window?: CheckinWindow | null;
  /** Server shortcut: window open, not cancelled, no record yet. */
  checkin_allowed?: boolean;
}

export interface StudentTodaySchedule {
  classes: StudentTodayClass[];
  term_state: TermState | null;
  day_status: DayStatus | null;
  /** Server date ("today" in the app timezone), when the envelope provides it. */
  date?: string | null;
}

/** Business-rule rejection codes returned by `POST /face-recognition/mark-attendance`
 * (docs/system/face-verification.md §7). */
export type CheckinRejectionCode =
  | 'already_recorded'
  | 'window_closed'
  | 'not_enrolled'
  | 'session_cancelled'
  | 'no_session_today'
  | 'between_terms'
  | 'face_mismatch'
  | 'no_face_detected'
  | 'subject_not_found'
  | 'too_many_attempts'
  | 'no_registered_face'
  | 'off_campus_network'
  | 'presence_code_required'
  | 'presence_code_invalid'
  | 'challenge_required'
  | 'challenge_invalid'
  | 'invalid_frames'
  | 'multiple_faces'
  | 'low_quality'
  | 'liveness_failed'
  | 'turned_too_far'
  | 'spoof_suspected'
  | 'liveness_unavailable';

/** Per-frame quality problems reported with `low_quality`. */
export type FaceQualityIssue = 'too_dark' | 'too_bright' | 'too_blurry' | 'too_small' | 'low_confidence' | 'not_frontal';

/** `GET /face-recognition/policy`: the public subset of the face verification policy. */
export interface FacePublicPolicy {
  require_liveness: boolean;
  require_head_turn: boolean;
  require_presence_code: boolean;
  require_campus_network: boolean;
  /** Whether face registration is compared with the office's photo of the student. */
  require_photo_match: boolean;
  /** Whether this device is on the campus network now; null when the check is off. */
  on_campus_network: boolean | null;
  frames_min: number;
  frames_max: number;
  challenge_ttl_seconds: number;
  presence_code_period_seconds: number;
  enrolment_min_images: number;
}

/** Full policy stored in the `face_verification` system setting (admin). */
export interface FacePolicySettings {
  match_threshold: number;
  consistency_threshold: number;
  duplicate_threshold: number;
  require_photo_match: boolean;
  require_liveness: boolean;
  antispoof_threshold: number;
  require_head_turn: boolean;
  head_turn_min_yaw: number;
  max_turn_yaw: number;
  frontal_max_yaw: number;
  challenge_ttl_seconds: number;
  frames_min: number;
  frames_max: number;
  require_presence_code: boolean;
  presence_code_period_seconds: number;
  require_campus_network: boolean;
  campus_networks: string[];
  max_failed_attempts: number;
  failed_attempt_window_minutes: number;
  min_detection_score: number;
  enrolment_min_detection_score: number;
  min_face_size_px: number;
  min_sharpness: number;
  min_brightness: number;
  max_brightness: number;
  enrolment_min_images: number;
}

/** `GET /system-settings/my-network`: the internet address this admin is using now. */
export interface MyNetwork {
  address: string | null;
  suggested_network: string | null;
  is_private: boolean;
}

export type FaceChallengeAction = 'turn_left' | 'turn_right' | 'front_left_right';
export type FaceChallengePurpose = 'checkin' | 'enrolment';

/** `POST /face-recognition/challenge`: single-use liveness challenge. */
export interface FaceChallenge {
  challenge_id: string;
  purpose: FaceChallengePurpose;
  /** `turn_left`/`turn_right` = the student's own left/right (preview is mirrored). */
  action: FaceChallengeAction;
  expires_at: string;
  ttl_seconds: number;
  frames_min: number;
  frames_max: number;
  requires_head_turn: boolean;
  requires_liveness: boolean;
  requires_presence_code: boolean;
  instructions: string;
}

/** `POST /face-recognition/test`: the camera checks of a check-in; nothing is recorded as attendance. */
export interface FaceTestResult {
  passed: boolean;
  message: string;
  code: string | null;
  quality_issues: FaceQualityIssue[] | null;
  retry_after_seconds: number | null;
}

export type FaceEnrollmentStatusValue = 'none' | 'enrolled' | 'reset' | 'deleted';

/** `GET /face-recognition/enrollment` (student's own enrolment state). */
export interface FaceEnrollmentStatus {
  status: FaceEnrollmentStatusValue;
  can_enroll: boolean;
  registered_at: string | null;
  model: string | null;
  template_count: number;
  consent_at: string | null;
  /** The office must add a photo of the student before they can register. */
  photo_missing: boolean;
  message?: string | null;
}

export interface FaceEnrollResult {
  success: boolean;
  message: string;
  details?: {
    images_processed?: number;
    valid_images?: number;
    poses?: { front?: number; left?: number; right?: number };
    template_count?: number;
    model?: string;
    image_results?: Array<Record<string, unknown>>;
  };
}

/** `GET /attendance/sessions/{id}/presence-code` (teacher of the session / admin). */
export interface PresenceCodeInfo {
  session_id: number;
  code: string;
  digits: number;
  period_seconds: number;
  expires_in_seconds: number;
  server_time: string;
  /** Whether check-in currently requires the code (policy). */
  required: boolean;
  /** Relative deep link; the QR encodes `window.location.origin + checkin_path`. */
  checkin_path: string;
  window: { opens_at: string | null; closes_at: string | null; state: CheckinWindowState | string | null };
  subject_name?: string | null;
  start_time?: string | null;
  end_time?: string | null;
}

/** `GET /attendance/sessions/{id}/checkin-count` (teacher of the session / admin). */
export interface CheckinCountInfo {
  session_id: number;
  roster_size: number;
  /** Present or late so far, marked by themselves or by staff. */
  checked_in: number;
  late: number;
  on_leave: number;
}

/** `GET /face-recognition/checkin-progress`: the student's own check-in while it runs. */
export interface CheckinProgress {
  state: 'idle' | 'waiting' | 'checking';
  ahead: number;
  estimated_seconds: number | null;
}

export interface FaceAttempt {
  id: number;
  student_id: number;
  student_name: string | null;
  roll_number: string | null;
  outcome: string;
  counts_as_failure: boolean;
  similarity: number | null;
  liveness_score: number | null;
  created_at: string;
}

export interface FaceAttemptsResponse {
  session_id: number;
  attempts: FaceAttempt[];
  summary: { total: number; successes: number; failures: number; by_outcome: Record<string, number> };
}

/** One stay in a class (faculty + semester). `end_date: null` = the current one. */
export interface ClassPeriod {
  faculty_id: number | null;
  faculty_name: string | null;
  semester: number;
  start_date: string | null;
  end_date: string | null;
  reason: 'moved' | 'promoted' | 'graduated' | null;
  changed_by: string | null;
}

/** What promoting a faculty today would do (`to_semester: null` = the class graduates). */
export interface PromotionPlan {
  faculty_id: number;
  faculty_name: string;
  duration_semesters: number;
  classes: { semester: number; to_semester: number | null; students: number }[];
  total_students: number;
  /** Each `code` must be sent back in `accepted_warnings`. */
  warnings: { code: string; message: string }[];
}

/** One class (faculty + semester) in one subject and term. */
export interface ResultClassRef {
  term_id: number;
  faculty_id: number;
  semester: number;
  subject_id: number;
}

/** A file (`file_name`, `size_bytes`) or a link (`url`) shared with a class. */
export interface CourseMaterial {
  id: number;
  title: string;
  description: string | null;
  url: string | null;
  file_name: string | null;
  size_bytes: number | null;
  created_at: string;
  created_by: string | null;
}

/** `GET /materials/classes`, `GET /assignments/classes`: `K` names what is counted per class. */
export interface ClassPage<K extends string> {
  term_id: number | null;
  terms: { id: number; name: string }[];
  total: number;
  classes: (ResultClassRef & { faculty_name: string; subject_name: string; subject_code: string; teachers: string[] } & Record<K, number>)[];
}

/** A class as its teachers and admins see it, with what may be uploaded to it. */
export interface ClassHeader extends ResultClassRef {
  term_name: string;
  faculty_name: string;
  subject_name: string;
  subject_code: string;
  can_edit: boolean;
  /** Set while the term hasn't started: students see what is in it from this day. */
  visible_from: string | null;
  file_types: string[];
  max_file_size: number;
}

/** `GET /materials?term_id&faculty_id&semester&subject_id` (staff). */
export interface ClassMaterials extends ClassHeader {
  materials: CourseMaterial[];
}

export interface Assignment {
  id: number;
  title: string;
  instructions: string | null;
  /** University time with its offset, e.g. `2026-12-08T17:00:00+05:45`. Show it with `assignments/format.ts`. */
  due_at: string;
  is_past_due: boolean;
  allow_late: boolean;
  /** Null: feedback only. */
  max_marks: number | null;
  file_name: string | null;
  size_bytes: number | null;
}

export interface AssignmentMark {
  marks: number | null;
  feedback: string | null;
  marked_at: string;
}

export interface AssignmentWork {
  submitted_at: string;
  late: boolean;
  text: string | null;
  files: { id: number; file_name: string; size_bytes: number }[];
}

/** `GET /assignments?term_id&faculty_id&semester&subject_id` (staff). */
export interface ClassAssignments extends ClassHeader {
  term_start: string;
  term_end: string;
  students: number;
  assignments: (Assignment & { handed_in: number; marked: number; to_mark: number })[];
}

export interface StudentSubmission {
  student_id: number;
  student_number: string;
  name: string;
  submitted_at: string | null;
  late: boolean;
  files: number;
  mark: AssignmentMark | null;
}

/** `GET /assignments/{id}/submissions` (staff): everyone in the class. */
export interface AssignmentSubmissions extends ClassHeader {
  assignment: Assignment;
  students: StudentSubmission[];
}

export interface MyAssignment extends Assignment {
  submission: AssignmentWork | null;
  mark: AssignmentMark | null;
  can_hand_in: boolean;
  closed_reason: string | null;
}

/** `GET /assignments/me`: the student's subjects of a term. */
export interface MyAssignments {
  term_id: number | null;
  terms: { id: number; name: string }[];
  file_types: string[];
  /** For all files of one hand-in together. */
  max_file_size: number;
  max_files: number;
  subjects: (ResultClassRef & { subject_name: string; subject_code: string; retake: boolean; assignments: MyAssignment[] })[];
}

/** What a teacher decides about an assignment. `due_at` is university time, `YYYY-MM-DDTHH:MM`. */
export type AssignmentTerms = Pick<Assignment, 'title' | 'instructions' | 'due_at' | 'allow_late' | 'max_marks'>;

/** `GET /materials/me`: the student's subjects of a term. */
export interface MyMaterials {
  term_id: number | null;
  terms: { id: number; name: string }[];
  subjects: (ResultClassRef & { subject_name: string; subject_code: string; retake: boolean; materials: CourseMaterial[] })[];
}

export type ResultStatus = 'not_started' | 'draft' | 'submitted' | 'published';

export interface ResultClass extends ResultClassRef {
  faculty_name: string;
  subject_name: string;
  subject_code: string;
  status: ResultStatus;
  /** Why the marks were sent back. */
  note: string | null;
  students_entered: number;
  teachers: string[];
}

export interface GradeStep {
  letter: string;
  min_percentage: number;
  points: number;
}

/** Best grade first; the last one is the failing grade (0%, 0 points). */
export interface GradingRules {
  internal_max: number;
  final_max: number;
  part_pass_percentage: number;
  scale: GradeStep[];
}

export interface MarkEntry {
  student_id: number;
  internal_marks: number | null;
  final_marks: number | null;
  final_absent: boolean;
}

/** Grades are null while marks are missing. */
export interface ResultSheetStudent extends MarkEntry {
  student_number: string;
  name: string;
  in_class: boolean;
  /** Sits this subject again with this class. */
  retake: boolean;
  /** Their internal marks last time, for a retake. */
  earlier_internal: { marks: number; max: number } | null;
  percentage: number | null;
  letter: string | null;
  grade_points: number | null;
  passed: boolean | null;
}

export interface ResultSheet extends ResultClassRef {
  term_name: string;
  faculty_name: string;
  subject_name: string;
  subject_code: string;
  teachers: string[];
  status: ResultStatus;
  note: string | null;
  rules: GradingRules;
  submitted_at: string | null;
  published_at: string | null;
  can_edit: boolean;
  can_publish: boolean;
  can_return: boolean;
  students: ResultSheetStudent[];
}

export type LeaveType = 'sick' | 'family' | 'official' | 'other';
/** Working days of leave in a year; `allowed` null = no limit. More than that is unpaid. */
export interface LeaveBalance {
  leave_type: LeaveType;
  allowed: number | null;
  used: number;
}

export type LeaveStatus = 'pending' | 'approved' | 'rejected' | 'cancelled';

export interface LeaveRequest {
  id: number;
  leave_type: LeaveType;
  start_date: string;
  end_date: string;
  days: number;
  reason: string;
  status: LeaveStatus;
  requested_at: string;
  decided_at: string | null;
  decision_note: string | null;
  cancelled_at: string | null;
  cancellation_reason: string | null;
}

export type MyLeaveRequest = LeaveRequest & { can_withdraw: boolean };

export interface MyLeavePage {
  total: number;
  earliest_start: string;
  latest_start: string;
  max_days: number;
  /** Teachers only: days of this year. */
  balance?: LeaveBalance[];
  requests: MyLeaveRequest[];
}

export interface PersonLeave extends LeaveRequest {
  role: 'student' | 'teacher' | 'staff';
  name: string;
  code: string;
  semester: number | null;
  faculty_name: string | null;
}

export interface LeaveDetail extends PersonLeave {
  decided_by: string | null;
  cancelled_by: string | null;
  other_requests: Pick<LeaveRequest, 'id' | 'leave_type' | 'start_date' | 'end_date' | 'days' | 'status'>[];
  /** Students: absences recorded on these days, and those this leave excused. */
  absences?: number;
  excused?: number;
  /** Teachers and other staff: what this leave takes from the allowance of its year. */
  working_days?: number;
  unpaid_days?: number;
  balance?: LeaveBalance[];
  /** Teachers: their classes on these days (the first 100). */
  class_count?: number;
  classes?: {
    date: string;
    start_time: string;
    end_time: string;
    subject_name: string | null;
    faculty_name: string | null;
    semester: number;
    status: string;
  }[];
}

export type LeaveResult = { id: number; status: LeaveStatus; records_changed: number };

export type ExamStatus = 'not_scheduled' | 'draft' | 'published';

/** A class of a term with its exam, if it is scheduled. */
export interface ExamClass extends ResultClassRef {
  faculty_name: string;
  subject_name: string;
  subject_code: string;
  exam_id: number | null;
  exam_date: string | null;
  start_time: string | null;
  end_time: string | null;
  status: ExamStatus;
  rooms: string[];
}

export interface ExamClassPage {
  term_id: number | null;
  terms: { id: number; name: string; exam_start: string | null; exam_end: string | null }[];
  /** Classes per status, for the chosen term, faculty and semester. */
  counts: Record<ExamStatus, number>;
  total: number;
  classes: ExamClass[];
}

export interface ExamRoom {
  id: number;
  name: string;
  capacity: number;
  is_active: boolean;
  /** Seats other exams leave at the time asked for. */
  free: number;
}

/** Whether a student may sit. `basis` is null for an invigilator, who only sees yes or no. */
export interface ExamStanding {
  allowed: boolean;
  basis: 'attendance' | 'no_attendance' | 'retake' | 'decision' | null;
  reason: string | null;
  percentage: number | null;
}

export interface ExamStudent extends ExamStanding {
  student_id: number;
  student_number: string;
  name: string;
  retake: boolean;
  room_id: number | null;
  room: string | null;
  seat_no: number | null;
  /** Another subject they sit at the same time. */
  clash: string | null;
}

export interface ExamDetail extends ResultClassRef {
  id: number;
  term_name: string;
  faculty_name: string;
  subject_name: string;
  subject_code: string;
  exam_date: string;
  start_time: string;
  end_time: string;
  status: 'draft' | 'published';
  rooms: { room_id: number; name: string; capacity: number; invigilator_id: number | null; invigilator_name: string | null }[];
  /** Classes are only known once the term has started. */
  term_started: boolean;
  can_edit: boolean;
  can_decide: boolean;
  minimum_percentage: number;
  students: ExamStudent[];
}

export interface ExamSummary {
  id: number;
  subject_name: string;
  subject_code: string;
  faculty_name: string;
  semester: number;
  term_name: string;
  exam_date: string;
  start_time: string;
  end_time: string;
}

export interface MyExams {
  student: { name: string; student_number: string; faculty_name: string | null; semester: number };
  minimum_percentage: number;
  exams: (ExamSummary & ExamStanding & { retake: boolean; room: string | null; seat_no: number | null })[];
}

export type TeacherExam = ExamSummary & { teaches: boolean; watches_room: string | null };

/** A retake with no published result yet. */
export interface Retake extends ResultClassRef {
  id: number;
  student_id: number;
  subject_name: string;
  faculty_name: string;
  term_name: string;
}

/** A subject a student failed and hasn't passed since. */
export interface UnpassedSubject {
  student_id: number;
  student_number: string;
  name: string;
  subject_id: number;
  subject_name: string;
  subject_code: string;
  letter: string;
  term_name: string;
  retake: Retake | null;
}

/** Everything published for one student. CGPA and credits use the best attempt at each subject. */
export interface StudentRecord {
  student: {
    id: number;
    name: string;
    student_number: string;
    faculty_name: string | null;
    semester: number;
    enrolled_on: string | null;
    graduated_on: string | null;
  };
  issued_on: string;
  terms: TermResults[];
  cgpa: number | null;
  credits: number;
  credits_earned: number;
  subjects_to_pass: number;
  retakes: Retake[];
}

export interface TermResults {
  term_id: number;
  term_name: string;
  faculty_name: string;
  semester: number;
  gpa: number | null;
  credits: number;
  credits_earned: number;
  /** Subjects of the class still to come; the GPA is provisional until this is 0. */
  unpublished_subjects: number;
  subjects: {
    subject_id: number;
    subject_name: string;
    subject_code: string;
    credits: number;
    internal_marks: number;
    internal_max: number;
    final_marks: number | null;
    final_max: number;
    final_absent: boolean;
    percentage: number;
    letter: string;
    grade_points: number;
    passed: boolean;
    retake: boolean;
    /** Whether this attempt is the one in the CGPA. */
    counted: boolean;
  }[];
}

export interface PromotionStudent {
  id: number;
  student_id: string;
  name: string;
}

/** `GET /students/{id}/notes` (staff only). */
export interface StudentNote {
  id: number;
  note: string;
  author_name: string;
  created_at: string;
}

/** `GET /students/{id}/face` (admin). */
export interface StudentFaceInfo {
  student_id: number;
  status: FaceEnrollmentStatusValue;
  registered_at: string | null;
  model: string | null;
  consent_at: string | null;
  /** When the office's photo was added; null when there is none. */
  photo_at: string | null;
  template_count: number;
  poses: string[];
  events: Array<{
    id: number;
    action: 'enrolled' | 'reset' | 'deleted' | 'duplicate_blocked' | 'spoof_blocked' | 'photo_blocked' | string;
    actor_name: string | null;
    reason: string | null;
    details: Record<string, unknown> | null;
    created_at: string;
  }>;
}

export interface FaceCheckinResult {
  success: boolean;
  message: string;
  code?: CheckinRejectionCode | string;
  current_status?: RecordStatus | null;
  status?: 'present' | 'late' | null;
  session_id?: number | null;
  subject_id?: number | null;
  window_state?: CheckinWindowState | null;
  opens_at?: string | null;
  closes_at?: string | null;
  attendanceMarked: boolean;
  studentId?: string;
  confidenceScore?: number;
  /** With `low_quality`: what to fix. */
  quality_issues?: FaceQualityIssue[] | null;
  /** With `too_many_attempts`: seconds until check-in unlocks. */
  retry_after_seconds?: number | null;
}

export interface TeacherRosterStudent {
  id: number;
  student_id: string;
  name: string;
  email: string;
  semester: number;
  year?: number;
  faculty_id?: number;
  /** `null` = not marked. Legacy servers may still send `no_data`/`system_inactive`. */
  attendance_status: RecordStatus | 'no_data' | 'system_inactive' | string | null;
  source?: AttendanceSource | null;
  record_id?: number | null;
  excluded_from_metrics?: boolean;
  enrolled?: boolean;
  /** On approved leave that day: an absence is recorded as excused. */
  on_leave?: boolean;
}

export interface TeacherRosterSession extends Partial<ClassSessionInfo> {
  id: number;
  status: SessionStatus;
  start_time: string;
  end_time: string;
}

export interface TeacherRosterResponse {
  students: TeacherRosterStudent[];
  date: string;
  semester: number;
  subject_id: number;
  total_students?: number;
  is_cancelled?: boolean;
  cancellation_reason?: string | null;
  session?: TeacherRosterSession | null;
  sessions?: TeacherRosterSession[];
  /** False when the server will reject edits (future class, outside edit window, cancelled...). */
  can_edit?: boolean;
  edit_block_reason?: string | null;
  late_count?: number;
  excused_count?: number;
  unmarked_count?: number;
  term_state?: TermState;
  [key: string]: unknown;
}

// ---------------------------------------------------------------------------
// Error helpers
// ---------------------------------------------------------------------------

export interface ApiEntryError {
  student_id?: number;
  code: string;
  message: string;
}

export interface ApiErrorInfo {
  status?: number;
  /** Structured error code, e.g. `invalid_entries`, `confirm_held`, `session_cancelled`. */
  code?: string;
  message: string;
  /** The raw `detail` value (string, object or FastAPI validation array). */
  detail: unknown;
  /** The whole error response body. */
  data?: unknown;
  errors?: ApiEntryError[];
}

const messageFromDetail = (detail: unknown, fallback: string): string => {
  if (typeof detail === 'string' && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const msgs = detail
      .map((d) => (d && typeof d === 'object' && 'msg' in d ? String((d as { msg: unknown }).msg) : ''))
      .filter(Boolean);
    if (msgs.length) return msgs.join('; ');
  }
  if (detail && typeof detail === 'object') {
    const d = detail as Record<string, unknown>;
    if (typeof d.message === 'string' && d.message) return d.message;
    if (typeof d.detail === 'string' && d.detail) return d.detail;
    if (typeof d.code === 'string' && d.code) return d.code.replace(/_/g, ' ');
  }
  return fallback;
};

/** Normalises any error thrown by `apiRequest` (or elsewhere) into a structured shape. */
export const parseApiError = (err: unknown): ApiErrorInfo => {
  const e = (err ?? {}) as { status?: number; message?: string; response?: { status?: number; data?: unknown } };
  const status = e.status ?? e.response?.status;
  const data = e.response?.data as Record<string, unknown> | null | undefined;
  const detail = data && typeof data === 'object' && 'detail' in data ? data.detail : data;
  let code: string | undefined;
  let errors: ApiEntryError[] | undefined;
  if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
    const d = detail as Record<string, unknown>;
    const nested = d.details && typeof d.details === 'object' ? (d.details as Record<string, unknown>) : null;
    if (typeof d.code === 'string') code = d.code;
    if (Array.isArray(d.errors)) errors = d.errors as ApiEntryError[];
    else if (nested && Array.isArray(nested.errors)) errors = nested.errors as ApiEntryError[];
  } else if (data && typeof data === 'object' && typeof data.code === 'string') {
    code = data.code as string;
  }
  const fallback = e.message && e.message !== '[object Object]' ? e.message : 'Request failed';
  return { status, code, message: messageFromDetail(detail, fallback), detail, data, errors };
};

/** Reads a field from a structured error `detail` object (e.g. `students_without_record`). */
export const getErrorDetailField = <T = unknown>(info: ApiErrorInfo, key: string): T | undefined => {
  const pick = (obj: unknown): unknown =>
    obj && typeof obj === 'object' && !Array.isArray(obj) ? (obj as Record<string, unknown>)[key] : undefined;
  // detail.key → detail.details.key → body.key (e.g. 404 `{detail, term_state}`)
  const fromDetail = pick(info.detail);
  if (fromDetail !== undefined) return fromDetail as T;
  const details =
    info.detail && typeof info.detail === 'object' && !Array.isArray(info.detail)
      ? (info.detail as Record<string, unknown>).details
      : undefined;
  const nested = pick(details);
  if (nested !== undefined) return nested as T;
  return pick(info.data) as T | undefined;
};

// ---------------------------------------------------------------------------
// Normalisers
// ---------------------------------------------------------------------------

const toNum = (v: unknown, fallback = 0): number => {
  const n = typeof v === 'number' ? v : typeof v === 'string' && v.trim() !== '' ? Number(v) : NaN;
  return Number.isFinite(n) ? n : fallback;
};

const normalizeBands = (raw: unknown): AttendanceBand[] => {
  if (!Array.isArray(raw)) return [];
  const bands = raw
    .map((b): AttendanceBand | null => {
      if (!b || typeof b !== 'object') return null;
      const r = b as Record<string, unknown>;
      const min = toNum(r.min ?? r.min_percentage, NaN);
      if (!Number.isFinite(min)) return null;
      const maxRaw = r.max ?? r.max_percentage_exclusive ?? r.max_percentage;
      const max = maxRaw === null || maxRaw === undefined ? null : toNum(maxRaw, NaN);
      const name = String(r.name ?? r.label ?? '');
      return {
        name,
        label: String(r.label ?? (name ? name.charAt(0).toUpperCase() + name.slice(1) : '')),
        min,
        max: max === null || !Number.isFinite(max) ? null : max,
        color: typeof r.color === 'string' ? r.color : undefined,
      };
    })
    .filter((b): b is AttendanceBand => b !== null);
  return bands.sort((a, b) => b.min - a.min);
};

const normalizePolicy = (raw: Record<string, unknown>): AttendancePolicy => ({
  minimum_percentage: toNum(raw.minimum_percentage, 75),
  late_counts_as_attended: raw.late_counts_as_attended !== false,
  checkin_opens_minutes_before: toNum(raw.checkin_opens_minutes_before, 10),
  late_after_minutes: toNum(raw.late_after_minutes, 10),
  checkin_closes_after_minutes: toNum(raw.checkin_closes_after_minutes, 20),
  finalize_grace_minutes: toNum(raw.finalize_grace_minutes, 15),
  teacher_edit_window_days: toNum(raw.teacher_edit_window_days, 7),
  weekly_off_days: Array.isArray(raw.weekly_off_days)
    ? (raw.weekly_off_days as unknown[]).map(String)
    : Array.isArray(raw.weekly_off_day_names)
      ? (raw.weekly_off_day_names as unknown[]).map(String)
      : [],
  bands: normalizeBands(raw.bands),
  term_state: (raw.term_state as TermState) || 'active',
  current_term: (raw.current_term as TermSummary | null) ?? null,
});

const POLICY_TTL_MS = 5 * 60 * 1000;
let policyCache: { value: AttendancePolicy; at: number } | null = null;
let policyInflight: Promise<AttendancePolicy> | null = null;

const normalizeStudentToday = (raw: unknown): StudentTodaySchedule => {
  if (Array.isArray(raw)) {
    return { classes: raw as StudentTodayClass[], term_state: null, day_status: null };
  }
  const r = (raw ?? {}) as Record<string, unknown>;
  const list = r.classes ?? r.schedules ?? r.sessions ?? r.items ?? r.data;
  const dayStatusRaw = r.day_status;
  const dayStatus =
    dayStatusRaw && typeof dayStatusRaw === 'object'
      ? ((dayStatusRaw as Record<string, unknown>).instructional
          ? 'instructional'
          : ((dayStatusRaw as Record<string, unknown>).reason as DayStatus | null) ?? null)
      : ((dayStatusRaw as DayStatus | null | undefined) ?? null);
  return {
    classes: Array.isArray(list) ? (list as StudentTodayClass[]) : [],
    term_state: (r.term_state as TermState | undefined) ?? null,
    day_status: dayStatus,
    date: typeof r.date === 'string' ? r.date : null,
  };
};

const appendIfDefined = (params: URLSearchParams, key: string, value: unknown) => {
  if (value !== undefined && value !== null && value !== '') params.append(key, String(value));
};

/** A teacher in `GET /teachers/list`. */
export interface DirectoryTeacher {
  id: number;
  teacher_id: string;
  name: string;
  user: { id: number; email: string; full_name: string; role: string; is_active: boolean };
  faculty_id?: number;
  department?: string;
  phone_number?: string;
  office_location?: string;
  created_at: string;
}

/** Query of `GET /students/list`. */
export interface StudentListQuery {
  /** Name, student ID, email, phone number, faculty or batch. */
  search?: string;
  faculty_id?: number | string;
  semester?: number[];
  year?: number[];
  batch?: number | string;
  face?: 'registered' | 'not_registered' | 'reset' | 'deleted';
  /** Only students whose photo the office hasn't added. */
  without_photo?: boolean;
  /** Only removed students. Without it they are left out. */
  removed?: boolean;
  sort?: 'name' | 'semester' | 'year' | 'batch';
  descending?: boolean;
  skip?: number;
  /** At most 200. */
  limit?: number;
}

/** `PUT /students/{id}/photo`, `POST /students/photos` */
export interface SavedPhoto {
  id: number;
  photo_at: string;
  /** Null when the student has no registered face. */
  matches_registered_face: boolean | null;
}

/** `GET /students/summary` */
export interface StudentSummary {
  total: number;
  without_face: number;
  without_photo: number;
  by_faculty: Array<{ faculty_id: number | null; count: number }>;
  batches: number[];
  /** Removed students, who are in none of the other counts. */
  removed: number;
}

const toStudent = (student: Record<string, unknown>): Student => {
  const user = (student.user as Record<string, unknown>) || {};
  const studentId = student.student_id ? String(student.student_id) : '';
  return {
    id: student.id?.toString() || '',
    name: user.full_name ? String(user.full_name) : '',
    email: user.email ? String(user.email) : '',
    rollNo: `R-${studentId}`,
    studentId,
    faculty: student.faculty ? String(student.faculty) : 'Unknown Faculty',
    faculty_id: student.faculty_id ? Number(student.faculty_id) : 0,
    semester: student.semester ? Number(student.semester) : 1,
    year: student.year ? Number(student.year) : 1,
    batch: student.batch ? Number(student.batch) : new Date().getFullYear(),
    phone_number: student.phone_number?.toString() || '',
    emergency_contact: student.emergency_contact?.toString() || '',
    profileImage: student.profile_image_url?.toString() || '',
    face_encoding: null,
    face_registered: !!student.face_registered,
    face_registered_at: (student.face_registered_at as string | null | undefined) ?? null,
    photo_at: (student.photo_at as string | null | undefined) ?? null,
    graduated_on: (student.graduated_on as string | null | undefined) ?? null,
    removed: user.is_active === false,
    face_enrollment_status: (student.face_enrollment_status as FaceEnrollmentStatusValue | undefined) ?? 'none',
  };
};

export type PaymentMethod = 'cash' | 'bank' | 'online' | 'cheque' | 'other';

/** A fee of one class. Students owe it only after the class was charged. */
export interface ClassFee {
  id: number;
  faculty_id: number;
  faculty_name: string;
  semester: number;
  name: string;
  amount: number;
  due_on: string;
  charged: number;
  /** Students in the class who aren't charged yet; null before the term starts. */
  to_charge: number | null;
}

export interface FeePage {
  term_id: number | null;
  terms: { id: number; name: string }[];
  total: number;
  /** Set while the term hasn't started: its classes can't be charged before this day. */
  starts_on: string | null;
  fees: ClassFee[];
}

export type FeeValues = Pick<ClassFee, 'name' | 'amount' | 'due_on'>;

export interface FeeStudentInfo {
  id: number;
  student_number: string;
  name: string;
  semester: number;
  faculty_name: string | null;
}

export interface FeePayment {
  id: number;
  receipt_no: number;
  amount: number;
  method: PaymentMethod;
  reference: string | null;
  paid_on: string;
  cancelled: boolean;
  cancel_reason: string | null;
  /** Staff only */
  received_by?: string | null;
  cancelled_by?: string | null;
}

export interface FeeCharge {
  id: number;
  description: string;
  /** Negative: a discount. */
  amount: number;
  due_on: string | null;
  /** What is still to pay of it. */
  open: number;
  is_overdue: boolean;
  added_on: string;
  /** Staff only */
  added_by?: string | null;
  can_cancel?: boolean;
  cancelled?: boolean;
  cancel_reason?: string | null;
  cancelled_by?: string | null;
}

/** `GET /fees/students/{id}` and `GET /fees/me`. */
export interface FeeAccount {
  /** Campus date */
  today: string;
  student: FeeStudentInfo;
  charged: number;
  discounts: number;
  paid: number;
  /** Negative: credit for later fees. */
  balance: number;
  overdue: number;
  next_due: { due_on: string; amount: number } | null;
  charges: FeeCharge[];
  payments: FeePayment[];
}

export interface Book {
  id: number;
  title: string;
  authors: string;
  isbn: string | null;
  publisher: string | null;
  edition: string | null;
  published_year: number | null;
  category: string | null;
  shelf: string | null;
  price: number | null;
  /** Copies the library still has (not lost or withdrawn), and how many of them are in. */
  copies: number;
  available: number;
}

export type BookValues = Omit<Book, 'id' | 'copies' | 'available'>;

export interface BookCopy {
  id: number;
  number: string;
  status: 'held' | 'lost' | 'withdrawn';
  lent: { to: string; due_on: string } | null;
}

export interface Borrower {
  user_id: number;
  name: string;
  /** Student or teacher ID. */
  number: string;
  is_student: boolean;
  faculty_name: string | null;
  semester: number | null;
  is_here: boolean;
}

export interface Loan {
  id: number;
  book_id: number;
  title: string;
  authors: string;
  number: string;
  lent_on: string;
  due_on: string;
  closed_on: string | null;
  outcome: 'returned' | 'lost' | null;
  renewals: number;
  days_late: number;
  /** Open: the fine so far. Closed: what is on the fee account. */
  fine: number;
  can_renew: boolean;
  /** Only for the office. */
  price?: number | null;
  note?: string | null;
}

export interface MyLoans {
  limit: number;
  days: number;
  max_renewals: number;
  fine_per_day: number;
  loans: Loan[];
  history: Loan[];
}

export interface ReturnedBook {
  title: string;
  number: string;
  name: string;
  days_late: number;
  charged: number;
}

export interface LibraryRules {
  student_books: number;
  student_days: number;
  teacher_books: number;
  teacher_days: number;
  max_renewals: number;
  fine_per_day: number;
  max_fine: number | null;
}

export interface Hostel {
  id: number;
  name: string;
  /** A reminder for the office; students' gender isn't stored. */
  residents: 'women' | 'men' | 'everyone';
  address: string | null;
  warden_name: string | null;
  warden_phone: string | null;
}

/** Beds of rooms out of use don't count. */
export type HostelSummary = Hostel & { rooms: number; beds: number; taken: number };

export interface HostelRoom {
  id: number;
  number: string;
  floor: string | null;
  beds: number;
  /** Per student; null = free of charge. */
  monthly_fee: number | null;
  in_use: boolean;
  residents: { student_id: number; name: string; moved_in: string }[];
}

type RoomValues = Pick<HostelRoom, 'floor' | 'beds' | 'monthly_fee'>;

export interface HostelStudent {
  id: number;
  student_number: string;
  name: string;
  semester: number;
  faculty_name: string | null;
  /** The place they already have. */
  place: string | null;
}

export interface HostelStay {
  id: number;
  hostel_id: number;
  hostel_name: string;
  room_id: number;
  room_number: string;
  floor: string | null;
  monthly_fee: number | null;
  moved_in: string;
  moved_out: string | null;
  /** False while the day of moving in is still to come. */
  has_begun: boolean;
}

export type HostelResident = HostelStay & { student: FeeStudentInfo & { is_studying: boolean } };

export interface HostelBill {
  id: number;
  hostel_id: number;
  hostel_name: string;
  /** First day of the month. */
  month: string;
  due_on: string;
  students: number;
  amount: number;
}

export type ContractKind = 'permanent' | 'fixed_term' | 'part_time';
export type StaffState = 'working' | 'starting' | 'left' | 'no_contract';
/** Null without an account. */
export type StaffAccount = 'teacher' | 'admin' | 'deactivated' | null;

/** Added to the basic salary each month; a deduction is negative. */
export interface PayItem {
  label: string;
  amount: number;
}

export interface ContractValues {
  kind: ContractKind;
  job_title: string;
  department: string | null;
  starts_on: string;
  /** The last day; null = no end agreed. */
  ends_on: string | null;
  basic_salary: number;
  pay_items: PayItem[];
  note: string | null;
}

/** `was_paid`: the pay in it can't change any more. The note is missing in one's own record. */
export type StaffContract = Omit<ContractValues, 'note'> & { id: number; note?: string | null; was_paid: boolean };

export interface StaffDetails {
  number: string;
  phone: string | null;
  home_address: string | null;
  emergency_contact: string | null;
  pan_number: string | null;
  bank_name: string | null;
  bank_account: string | null;
}

export interface StaffRow {
  id: number;
  number: string;
  name: string;
  account: StaffAccount;
  state: StaffState;
  job_title: string | null;
  department: string | null;
  starts_on: string | null;
  ends_on: string | null;
}

export interface StaffRecord extends StaffDetails {
  id: number;
  name: string;
  email: string | null;
  account: StaffAccount;
  state: StaffState;
  /** The contract that counts today, or the nearest one. */
  contract_id: number | null;
  contracts: StaffContract[];
  leave_year: number;
  balance: LeaveBalance[];
  leave: Pick<LeaveRequest, 'id' | 'leave_type' | 'start_date' | 'end_date' | 'days' | 'status'>[];
  payslips: { id: number; month: string; net: number; paid_on: string | null }[];
  /** When the photo for the ID card was added. */
  photo_at: string | null;
}

/** A teacher or admin without a staff record. */
export interface StaffAccountOption {
  user_id: number;
  name: string;
  is_teacher: boolean;
  number: string | null;
  phone: string | null;
}

export type LeaveAllowance = Record<LeaveType, number | null>;

export interface SalaryMonth {
  id: number;
  /** First day of the month. */
  month: string;
  status: 'draft' | 'final';
  paid_on: string | null;
}

export interface SalarySlip {
  /** Null while the month is a draft. */
  payslip_id: number | null;
  staff_id: number;
  number: string;
  name: string;
  job_title: string | null;
  has_bank: boolean;
  lines: (PayItem & { extra_id?: number })[];
  gross: number;
  deductions: number;
  net: number;
}

/** `people` and the sums are of everybody, `total` of those who match the search. */
export interface SalaryMonthDetail extends SalaryMonth {
  people: number;
  without_bank: number;
  gross: number;
  deductions: number;
  net: number;
  total: number;
  payslips: SalarySlip[];
}

export interface Payslip {
  id: number;
  run_id: number;
  staff_id: number;
  month: string;
  paid_on: string | null;
  number: string;
  name: string;
  job_title: string | null;
  department: string | null;
  pan_number: string | null;
  bank_name: string | null;
  bank_account: string | null;
  lines: PayItem[];
  gross: number;
  deductions: number;
  net: number;
}

/** What is printed about the university; an empty text is left out. */
export interface UniversityWords {
  name: string;
  address: string;
  phone: string;
  email: string;
  website: string;
  /** Who signs ID cards, e.g. "Registrar". */
  card_signer: string;
}

export interface University extends UniversityWords {
  /** When the logo was added; null when there is none. */
  logo_at: string | null;
}

export interface IdCard {
  id: number;
  number: string;
  name: string;
  /** The faculty of a student, the job of staff. */
  title: string;
  detail: string | null;
  /** The last day of somebody's contracts. */
  ends_on: string | null;
  /** Data URL. */
  photo: string;
}

export interface IdCardsPage {
  issued_on: string;
  suggested_until: string;
  /** People with a photo; `cards` is one page of them. */
  total: number;
  /** `people`: the first 20. */
  without_photo: { total: number; people: { number: string; name: string }[] };
  cards: IdCard[];
}

export interface FeeStudentsPage {
  total: number;
  owed: number;
  overdue: number;
  students: (FeeStudentInfo & { is_studying: boolean; balance: number; overdue: number })[];
}

export interface FeePaymentsPage {
  from: string;
  to: string;
  total: number;
  amount: number;
  by_method: { method: PaymentMethod; amount: number }[];
  payments: (FeePayment & { student_id: number; student_number: string; name: string })[];
}

export type GuardianRelation = 'father' | 'mother' | 'spouse' | 'guardian' | 'other';

/** Someone who may see a student's records. */
export interface Guardian {
  /** Of the link to this student */
  id: number;
  full_name: string;
  email: string;
  relation: GuardianRelation;
  added_at: string;
}

/** `setup_url` is shown once; null when the guardian already has an account. */
export type GuardianSetup = AccountSetup;

export type ApplicationStatus = 'submitted' | 'waitlisted' | 'accepted' | 'rejected' | 'withdrawn' | 'enrolled';
export type AdmissionDecision = Extract<ApplicationStatus, 'accepted' | 'waitlisted' | 'rejected'>;

interface AdmissionPeriod {
  id: number;
  name: string;
  opens_on: string;
  closes_on: string;
  starts_on: string;
  instructions: string | null;
}

/** What the public application form offers today. */
export interface OpenAdmissions {
  rounds: (AdmissionPeriod & { faculties: { id: number; name: string }[] })[];
  next: { name: string; opens_on: string } | null;
  file_types: string[];
  max_files: number;
  max_file_size: number;
}

export interface AdmissionRound extends AdmissionPeriod {
  state: 'upcoming' | 'open' | 'closed';
  /** `seats` null = no limit; `taken` counts accepted and enrolled people. */
  faculties: { faculty_id: number; faculty_name: string; seats: number | null; taken: number }[];
  counts: Record<ApplicationStatus, number>;
}

export interface AdmissionRoundInput extends Omit<AdmissionPeriod, 'id'> {
  faculties: { faculty_id: number; seats: number | null }[];
}

/** What an applicant fills in. */
export interface ApplicationPerson {
  full_name: string;
  email: string;
  phone_number: string;
  date_of_birth: string;
  address: string;
  guardian_name: string;
  guardian_phone: string;
  school: string;
  qualification: string;
  grade: string;
  completed_year: number;
}

export interface ApplicationForm extends ApplicationPerson {
  round_id: number;
  faculty_id: number;
  agreed: true;
}

/** What an applicant sees of their own application. */
export interface OwnApplication {
  reference: string;
  full_name: string;
  round_name: string;
  faculty_name: string;
  starts_on: string;
  status: ApplicationStatus;
  note: string | null;
  submitted_at: string;
  decided_at: string | null;
  student_number: string | null;
  can_withdraw: boolean;
}

export interface ApplicationRow {
  id: number;
  reference: string;
  full_name: string;
  email: string;
  faculty_id: number;
  faculty_name: string;
  qualification: string;
  grade: string;
  status: ApplicationStatus;
  submitted_at: string;
}

export interface ApplicationDetail extends ApplicationRow, ApplicationPerson {
  decision_note: string | null;
  decided_by: string | null;
  decided_at: string | null;
  student_id: number | null;
  student_number: string | null;
  seats: number | null;
  taken: number;
  /** Somebody already has an account with this email, so this person can't be enrolled. */
  email_in_use: boolean;
  /** The applicant gets the decision by email too. */
  emails_applicant: boolean;
  files: { id: number; file_name: string; size_bytes: number }[];
}

/** `setup_url`, to choose a password, is shown once. */
export interface EnrolledApplicant {
  student_id: number;
  student_number: string;
  full_name: string;
  email: string;
  faculty_name: string;
  setup_url: string;
  link_expires_at: string;
}

/** A student the signed-in guardian may see. */
export interface GuardianStudent {
  id: number;
  name: string;
  student_number: string;
  faculty_name: string | null;
  semester: number;
  graduated_on: string | null;
  relation: GuardianRelation;
  /** Whether the evening email includes this student; null while the server sends no email. */
  email_updates: boolean | null;
}

interface GuardianMetrics {
  percentage: number | null;
  has_data: boolean;
  considered: number;
  attended: number;
  present: number;
  late: number;
  absent: number;
  excused: number;
  eligible: boolean | null;
  eligibility_provisional: boolean;
}

export interface GuardianAttendance {
  term: { id: number; name: string } | null;
  overall: GuardianMetrics;
  per_subject: (GuardianMetrics & { subject_id: number; subject_name: string | null; subject_code: string | null })[];
  eligibility: { minimum_percentage: number };
}

export interface GuardianClassRecord {
  id: number;
  date: string;
  start_time: string;
  end_time: string;
  subject_name: string;
  status: 'present' | 'late' | 'absent' | 'excused';
}

const definedParams = (values: Record<string, string | number | undefined>) => {
  const params = new URLSearchParams();
  Object.entries(values).forEach(([name, value]) => value !== undefined && params.set(name, String(value)));
  return params;
};

/** A multipart body with the class and the values that aren't null. */
const classForm = ({ term_id, faculty_id, semester, subject_id }: ResultClassRef, values: object, file: File | null) => {
  const form = new FormData();
  Object.entries({ term_id, faculty_id, semester, subject_id, ...values }).forEach(
    ([name, value]) => value !== null && form.set(name, String(value)),
  );
  if (file) form.set('file', file);
  return form;
};

const withQuery = (path: string, params: URLSearchParams) => {
  const qs = params.toString();
  return qs ? `${path}?${qs}` : path;
};

/** Drops `undefined` keys so optional contract fields are omitted rather than sent as null. */
const compact = <T extends object>(obj: T): Partial<T> =>
  Object.fromEntries(Object.entries(obj).filter(([, v]) => v !== undefined)) as Partial<T>;

// Core fetch wrapper that injects Authorization header and parses JSON
/** What importing a file of people would do. */
export interface ImportCheck {
  ready: number;
  existing: number;
  problem_count: number;
  problems: { line: number; message: string }[];
  ignored_columns: string[];
}

export interface ImportResult {
  created: number;
  existing: number;
  links_expire_at: string;
}

export interface TeacherImportCheck extends ImportCheck {
  faculties: { faculty: string | null; teachers: number }[];
  sample: { line: number; full_name: string; email: string; teacher_id: string | null; faculty: string | null; department: string | null }[];
}

export interface TeacherImportResult extends ImportResult {
  /** The links are returned only here */
  accounts: { teacher_id: string; full_name: string; email: string; faculty: string | null; setup_url: string }[];
}

export interface StudentImportCheck extends ImportCheck {
  classes: { faculty: string; semester: number; students: number }[];
  sample: { line: number; full_name: string; email: string; student_id: string | null; faculty: string; semester: number; batch: number }[];
}

export interface StudentImportResult extends ImportResult {
  /** The links are returned only here */
  accounts: { student_id: string; full_name: string; email: string; faculty: string; semester: number; setup_url: string }[];
}

const apiRequest = async <T = any>(
  path: string,
  options: (RequestInit & { skipAuth?: boolean; _retry?: boolean; asBlob?: boolean }) = {}
): Promise<T> => {
  const token = getAuthToken();
  const headers: Record<string, string> = {
    // For a form with a file, the browser sets the type itself
    ...(options.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
    ...(options.headers as Record<string, string> | undefined),
  };
  
  // Always include Authorization header if token exists and skipAuth is not true
  if (!options.skipAuth && token) {
    headers['Authorization'] = `Bearer ${token}`;
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
    // Ensure credentials are included for CORS
    credentials: 'include',
  });

  // Handle authentication errors
  if (res.status === 401 || res.status === 403) {
    const errorText = await res.text().catch(() => '');
    console.warn(`[API] Authentication error ${res.status}:`, errorText || res.statusText);

    // Try to parse error details
    let errorDetails: any;
    try {
      errorDetails = errorText ? JSON.parse(errorText) : null;
    } catch {
      errorDetails = { detail: errorText || 'Authentication failed' };
    }

    // A 403 means "signed in, but not allowed", so only a 401 ends the session. If the token was
    // replaced while this request was on its way (refresh, new sign-in), retry with the new one.
    if (res.status === 401 && !options.skipAuth) {
      const current = getAuthToken();
      if (current && current !== token) {
        if (!options._retry) return apiRequest<T>(path, { ...options, _retry: true });
      } else if (token) {
        clearAuthToken();
        window.dispatchEvent(new Event(SESSION_ENDED_EVENT));
      }
    }

    const error = new Error(messageFromDetail(errorDetails?.detail, 'Not authenticated'));
    (error as any).status = res.status;
    (error as any).response = { status: res.status, data: errorDetails };
    throw error;
  }

  // Handle other HTTP errors
  if (!res.ok) {
    const errorText = await res.text().catch(() => '');
    let errorDetails;
    try {
      errorDetails = errorText ? JSON.parse(errorText) : null;
    } catch {
      errorDetails = { detail: errorText || `Request failed: ${res.status}` };
    }
    
    // `detail` may be a string, a structured object ({code, message, errors}) or a
    // FastAPI validation array — never surface "[object Object]".
    const error = new Error(messageFromDetail(errorDetails?.detail, `Request failed: ${res.status}`));
    (error as any).status = res.status;
    (error as any).response = { status: res.status, data: errorDetails };
    throw error;
  }

  if (options.asBlob) return (await res.blob()) as unknown as T;

  // Gracefully handle empty responses (e.g., 204 No Content)
  const contentType = res.headers.get('content-type') || '';
  const contentLength = res.headers.get('content-length');
  const isNoContent = res.status === 204 || contentLength === '0';

  if (isNoContent) {
    // Return undefined for no-content responses
    return undefined as unknown as T;
  }

  // If server claims JSON but returns empty body, avoid JSON parse error
  if (contentType.includes('application/json')) {
    const raw = await res.text();
    if (!raw || raw.trim() === '') {
      return undefined as unknown as T;
    }
    try {
      return JSON.parse(raw) as T;
    } catch (err) {
      console.warn('[API] Failed to parse JSON; returning raw text', err);
      return raw as unknown as T;
    }
  }

  // Fallback to text for non-JSON responses
  const text = await res.text();
  return text as unknown as T;
};

// API client methods
export const api = {
  // Auth methods
  auth: {
    login: async (email: string, password: string): Promise<AuthResponse> => {
      const response = await apiRequest('/auth/login', {
        method: 'POST',
        body: JSON.stringify({ email, password }),
        skipAuth: true, // Don't include auth header for login
      });

      // Validate response structure
      if (!response || !response.access_token) {
        throw new Error('Invalid login response: missing access token');
      }

      // Store token in localStorage
      setAuthToken(response.access_token);
      
      return {
        user: {
          id: response.user.id.toString(),
          name: response.user.full_name,
          email: response.user.email,
          role: response.user.role,
          permissions: response.user.permissions ?? [],
        },
        token: response.access_token,
      };
    },

    register: async (userData: RegisterData): Promise<AuthResponse> => {
      try {
        const response = await apiRequest('/auth/register-student', {
          method: 'POST',
          body: JSON.stringify({
            user: {
              email: userData.email,
              full_name: userData.name,
              password: userData.password,
            },
            student_id: `STU${Date.now()}`,
            class_name: 'General',
            year: new Date().getFullYear(),
            phone_number: '',
            emergency_contact: '',
          }),
        });

        return {
          user: {
            id: response.user_id?.toString() || '',
            name: response.user?.full_name || userData.name,
            email: response.user?.email || userData.email,
            role: 'student',
          },
          token: '', // No token returned from registration
        };
      } catch (error) {
        throw new Error('Registration failed');
      }
    },

    /** Ends the session on the server too. Signs out locally even when the server can't be reached. */
    logout: async (): Promise<void> => {
      try {
        if (getAuthToken()) await apiRequest('/auth/logout', { method: 'POST' });
      } catch (error) {
        console.warn('[API] Could not end the session on the server:', error);
      } finally {
        clearAuthToken();
      }
    },

    /** Change your own password; every other device is signed out. */
    changePassword: async (currentPassword: string, newPassword: string): Promise<{ success: boolean; message: string }> => {
      return apiRequest('/auth/change-password', {
        method: 'POST',
        body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
      });
    },

    getUser: async (): Promise<User> => {
      try {
        const response = await apiRequest('/auth/me');
        return {
          id: response.id.toString(),
          name: response.full_name,
          email: response.email,
          role: response.role,
          permissions: response.permissions ?? [],
        };
      } catch (error) {
        throw new Error('Failed to get user');
      }
    },

    /** Swap a still-valid token for a fresh one. The server refuses expired tokens, so call it early. */
    refreshToken: async (): Promise<void> => {
      const before = getAuthToken();
      const response = await apiRequest('/auth/refresh-token', { method: 'POST' });
      // Signed out (or in again) meanwhile: don't bring the old session back.
      if (response?.access_token && getAuthToken() === before) setAuthToken(response.access_token);
    },

    checkAuthStatus: async (): Promise<boolean> => {
      try {
        const token = getAuthToken();
        if (!token || (tokenExpiry(token) ?? 0) <= Date.now()) return false;
        await api.auth.getUser();
        return true;
      } catch {
        return false;
      }
    },
  },

  // Students methods
  students: {
    /** What importing this CSV text would do; changes nothing. */
    checkImport: async (csv: string): Promise<StudentImportCheck> =>
      apiRequest('/students/import/check', { method: 'POST', body: JSON.stringify({ csv }) }),
    /** Adds every new student or nobody. `expected` is `ready` from the check. */
    runImport: async (csv: string, expected: number): Promise<StudentImportResult> =>
      apiRequest('/students/import', { method: 'POST', body: JSON.stringify({ csv, expected }) }),

    /** One page of the students the user may see, searched and filtered by the server. */
    list: async (query: StudentListQuery = {}): Promise<{ total: number; items: Student[] }> => {
      const params = new URLSearchParams();
      const { semester = [], year = [], ...rest } = query;
      Object.entries(rest).forEach(([key, value]) => appendIfDefined(params, key, value));
      semester.forEach((n) => params.append('semester', String(n)));
      year.forEach((n) => params.append('year', String(n)));
      const response = await apiRequest(withQuery('/students/list', params));
      return { total: response.total, items: response.items.map(toStudent) };
    },

    /** Counts of the students the user may see. */
    getSummary: async (): Promise<StudentSummary> => apiRequest('/students/summary'),

    /** The logged-in student's own record. */
    getMe: async (): Promise<Student | null> => {
      const own = await apiRequest('/students/');
      return own?.[0] ? toStudent(own[0]) : null;
    },

    getById: async (id: string): Promise<Student> => toStudent(await apiRequest(`/students/${id}`)),

    /** The student's classes, the current one first. */
    classHistory: async (id: string | number): Promise<ClassPeriod[]> =>
      (await apiRequest(`/students/${id}/class-history`)).periods,

    /** Staff notes about a student, newest first (never shown to students). */
    getNotes: async (id: string | number): Promise<StudentNote[]> => {
      return (await apiRequest(`/students/${id}/notes`)) ?? [];
    },

    addNote: async (id: string | number, note: string): Promise<StudentNote> => {
      return apiRequest(`/students/${id}/notes`, { method: 'POST', body: JSON.stringify({ note }) });
    },

    /** Whether a picture (data URL) can be a student's photo; saves nothing. Throws with the reason if not. */
    checkPhoto: async (photo: string): Promise<{ ok: boolean }> =>
      apiRequest('/students/photos/check', { method: 'POST', body: JSON.stringify({ photo }) }),
    setPhoto: async (id: string | number, photo: string): Promise<SavedPhoto> =>
      apiRequest(`/students/${id}/photo`, { method: 'PUT', body: JSON.stringify({ photo }) }),
    /** Add or replace the photo of the student with this student ID. */
    addPhoto: async (studentCode: string, photo: string): Promise<SavedPhoto> =>
      apiRequest('/students/photos', { method: 'POST', body: JSON.stringify({ student_id: studentCode, photo }) }),
    getPhoto: async (id: string | number): Promise<Blob> => apiRequest(`/students/${id}/photo`, { asBlob: true }),

    /** Admin: face enrolment status, templates and audit events. */
    getFace: async (id: string | number): Promise<StudentFaceInfo> => {
      return apiRequest(`/students/${id}/face`);
    },

    /** Admin: delete a student's face templates so they can enrol again (reason required). */
    resetFace: async (id: string | number, reason: string): Promise<{ success: boolean; message: string }> => {
      const response = await apiRequest(`/students/${id}/face/reset`, {
        method: 'POST',
        body: JSON.stringify({ reason }),
      });
      return { success: !!response?.success, message: response?.message || '' };
    },

    create: async (studentData: StudentCreateData): Promise<Student & AccountSetup> => {
      const response = await apiRequest('/students/', {
        method: 'POST',
        body: JSON.stringify({
          user: {
            email: studentData.email,
            full_name: studentData.name,
          },
          student_id: studentData.studentId,
          faculty_id: studentData.faculty_id,
          semester: studentData.semester || 1,
          year: studentData.year || 1,
          batch: studentData.batch || new Date().getFullYear(),
          phone_number: studentData.phone_number || null,
          emergency_contact: studentData.emergency_contact || null,
          photo: studentData.photo,
        }),
      });

      return {
        id: response.id.toString(),
        name: response.user ? response.user.full_name : studentData.name,
        email: response.user ? response.user.email : studentData.email,
        rollNo: `R-${response.student_id}`,
        studentId: response.student_id,
        faculty: response.faculty || 'Unknown',
        semester: response.semester || studentData.semester,
        year: response.year || studentData.year,
        batch: response.batch || studentData.batch,
        profileImage: response.profile_image_url || '',
        setup_url: response.setup_url ?? null,
        link_expires_at: response.link_expires_at ?? null,
      } as Student & AccountSetup;
    },

    update: async (id: string, updateData: Record<string, unknown>) => {
      const response = await apiRequest(`/students/${id}`, {
        method: 'PUT',
        body: JSON.stringify(updateData),
      });
      return {
        id: response.id.toString(),
        name: response.user ? response.user.full_name : '',
        email: response.user ? response.user.email : '',
        rollNo: `R-${response.student_id}`,
        studentId: response.student_id,
        faculty: response.faculty || 'Unknown Faculty',
        semester: response.semester || 1,
        year: response.year || 1,
        batch: response.batch || new Date().getFullYear(),
        profileImage: response.profile_image_url || '',
      } as Student;
    },

    delete: async (id: string): Promise<void> => {
      if (!id || id.trim() === '') throw new Error(`Invalid student ID: ${id}`);
      await apiRequest(`/students/${id}`, { method: 'DELETE' });
    },

    /** Bring back a removed student. */
    restore: async (id: string): Promise<void> => {
      await apiRequest(`/students/${id}/restore`, { method: 'POST' });
    },
  },

  // Attendance methods (unified, snake_case params, no trailing slash)
  attendance: {
    getAll: async (filters: AttendanceFilters = {}): Promise<{ records: Attendance[]; total: number; hasMore: boolean }> => {
      const params = new URLSearchParams();
      if (filters.studentId) params.append('student_id', filters.studentId);
      if (filters.subjectId) params.append('subject_id', filters.subjectId);
      if (filters.status) params.append('status', filters.status);
      if (filters.date) params.append('date', filters.date);
      if (filters.startDate) params.append('start_date', filters.startDate);
      if (filters.endDate) params.append('end_date', filters.endDate);
      if (filters.search) params.append('search', filters.search);
      if (filters.faculty_id) params.append('faculty_id', filters.faculty_id.toString());
      if (filters.semester) params.append('semester', filters.semester.toString());
      if (filters.limit) params.append('limit', filters.limit.toString());
      if (filters.skip !== undefined) params.append('skip', filters.skip.toString());
      const endpoint = params.toString() ? `/attendance?${params}` : '/attendance';
      const response = await apiRequest(endpoint);
      
      // Handle both old array response and new paginated response
      if (Array.isArray(response)) {
        // Old format - return as-is with default metadata
        const records = response.map((record: Record<string, unknown>) => ({
          id: record?.id?.toString?.() || '',
          studentId: record?.student_id?.toString?.() || record?.studentId?.toString?.() || '',
          studentName: (record as any)?.studentName || (record as any)?.student_name || 'Unknown Student',
          studentNumber: (record as any)?.studentNumber || (record as any)?.student_number || 'N/A',
          subjectId: record?.subjectId?.toString?.() || record?.subject_id?.toString?.() || record?.class_id?.toString?.() || '',
          subjectName: (record as any)?.subjectName?.toString?.() || (record as any)?.subject_name?.toString?.(),
          subjectCode: (record as any)?.subjectCode?.toString?.() || (record as any)?.subject_code?.toString?.(),
          date: (record?.date ?? '').toString(),
          status: (record?.status ?? 'absent') as Attendance['status'],
          timeIn: (record as any)?.timeIn?.toString?.() || (record as any)?.time_in?.toString?.(),
          timeOut: (record as any)?.timeOut?.toString?.() || (record as any)?.time_out?.toString?.(),
          createdAt: (record as any)?.createdAt?.toString?.() || (record as any)?.created_at?.toString?.(),
          is_cancelled: (record as any)?.is_cancelled || false,
          cancellation_reason: (record as any)?.cancellation_reason,
        }));
        return { records, total: records.length, hasMore: false };
      }
      
      // New paginated format
      const recordsList = Array.isArray(response.records) ? response.records : [];
      const records = recordsList.map((record: Record<string, unknown>) => ({
        id: record?.id?.toString?.() || '',
        studentId: record?.student_id?.toString?.() || record?.studentId?.toString?.() || '',
        studentName: (record as any)?.studentName || (record as any)?.student_name || 'Unknown Student',
        studentNumber: (record as any)?.studentNumber || (record as any)?.student_number || 'N/A',
        subjectId: record?.subjectId?.toString?.() || record?.subject_id?.toString?.() || record?.class_id?.toString?.() || '',
        subjectName: (record as any)?.subjectName?.toString?.() || (record as any)?.subject_name?.toString?.(),
        subjectCode: (record as any)?.subjectCode?.toString?.() || (record as any)?.subject_code?.toString?.(),
        date: (record?.date ?? '').toString(),
        status: (record?.status ?? 'absent') as Attendance['status'],
        timeIn: (record as any)?.timeIn?.toString?.() || (record as any)?.time_in?.toString?.(),
        timeOut: (record as any)?.timeOut?.toString?.() || (record as any)?.time_out?.toString?.(),
        createdAt: (record as any)?.createdAt?.toString?.() || (record as any)?.created_at?.toString?.(),
        is_cancelled: (record as any)?.is_cancelled || false,
        cancellation_reason: (record as any)?.cancellation_reason,
      }));
      
      return {
        records,
        total: response.total || records.length,
        hasMore: response.hasMore || false
      };
    },

    getById: async (id: string): Promise<Attendance> => {
      const response = await apiRequest(`/attendance/${id}`);
      return {
        id: response.id.toString(),
        studentId: response.student_id?.toString() || response.studentId?.toString(),
        subjectId: response.subject_id?.toString() || response.class_id?.toString() || '',
        date: response.date,
        status: response.status,
        timeIn: (response as any)?.timeIn || (response as any)?.time_in,
        timeOut: (response as any)?.timeOut || (response as any)?.time_out,
        createdAt: (response as any)?.createdAt || (response as any)?.created_at,
      } as Attendance;
    },

    create: async (attendance: Omit<Attendance, 'id'>) => {
      const response = await apiRequest('/attendance', {
        method: 'POST',
        body: JSON.stringify({
          student_id: parseInt(attendance.studentId),
          subject_id: parseInt(attendance.subjectId),
          date: attendance.date,
          status: attendance.status,
        }),
      });
      return {
        id: response.id.toString(),
        studentId: response.student_id?.toString() || '',
        subjectId: (response.subject_id ?? response.class_id)?.toString?.() || '',
        date: response.date,
        status: response.status,
        timeIn: (response as any)?.timeIn || (response as any)?.time_in,
        timeOut: (response as any)?.timeOut || (response as any)?.time_out,
        createdAt: (response as any)?.createdAt || (response as any)?.created_at,
      } as Attendance;
    },

    getSummary: async (filters: AttendanceFilters = {}): Promise<AttendanceSummary> => {
      const params = new URLSearchParams();
      if (filters.studentId) params.append('student_id', filters.studentId);
      if (filters.startDate) params.append('start_date', filters.startDate);
      if (filters.endDate) params.append('end_date', filters.endDate);
      const endpoint = params.toString()
        ? `/attendance/summary?${params}`
        : '/attendance/summary';
      const response = await apiRequest(endpoint);
      // Keep every server field (percentage, has_data, eligible, band, term_state, …) and
      // add the legacy camelCase shape older screens read.
      return {
        ...response,
        present: response.present || 0,
        absent: response.absent || 0,
        late: response.late || 0,
        excused: response.excused || 0,
        total: response.total || 0,
        percentagePresent: response.percentage_present ?? response.percentagePresent ?? 0,
      } as AttendanceSummary;
    },

    getCalendar: async (year: number, month: number) => {
      try {
        const response = await apiRequest(`/attendance/calendar?year=${year}&month=${month}`);
        
        // The backend returns { calendar_data: [...], month: X, year: Y }
        // We need to extract calendar_data
        return {
          calendar_data: response.calendar_data || response || []
        };
      } catch (error) {
        console.error('API: Calendar request failed:', error);
        return {
          calendar_data: []
        };
      }
    },

    /**
     * Admin register view. Per student: `attendance_status` (null when unmarked),
     * `record_id`, `source`, `excluded_from_metrics`; top level `session`, `sessions`,
     * `session_id`. Pass `sessionId`/`startTime` to pick a slot when there are several.
     */
    getStudentsBySubject: async (
      facultyId: number,
      semester: number,
      subjectId: number,
      date?: string,
      slot: { sessionId?: number | null; startTime?: string | null } = {}
    ) => {
      const params = new URLSearchParams({
        faculty_id: facultyId.toString(),
        semester: semester.toString(),
        subject_id: subjectId.toString(),
      });
      if (date) params.append('date', date);
      appendIfDefined(params, 'session_id', slot.sessionId);
      appendIfDefined(params, 'start_time', slot.startTime);
      return apiRequest(`/attendance/students-by-subject?${params}`);
    },

    /**
     * Admin single-record write (`POST /attendance`). Errors: 409 `confirm_held`
     * (detail.students_without_record) unless `confirm_held: true`; 400 for reason /
     * validation problems; 409 `session_cancelled`.
     */
    recordSingle: async (body: SingleRecordInput): Promise<Record<string, any>> =>
      apiRequest('/attendance', { method: 'POST', body: JSON.stringify(compact({ ...body })) }),

    /**
     * Admin register submission for the resolved session (subject + date, optionally
     * `session_id`/`start_time`/`faculty_id`/`semester`). Send only changed rows.
     * Returns `session_id`, `results`, `unchanged_records`, `session_status`, `submitted`.
     * Errors: 400 `invalid_entries` (detail.errors), 404 `session_not_found`,
     * 409 `ambiguous_session` / `session_cancelled` / `confirm_held` (see `parseApiError`).
     */
    markBulk: async (attendanceData: {
      subject_id: number;
      date?: string;
      session_id?: number;
      start_time?: string;
      faculty_id?: number;
      semester?: number;
      students: Array<{ student_id: number; status: string; reason?: string }>;
    } & RegisterSubmitOptions): Promise<RegisterResult> => {
      return apiRequest('/attendance/mark-bulk', {
        method: 'POST',
        body: JSON.stringify(compact(attendanceData)),
      });
    },

    getStudentSubjectBreakdown: async (studentId: number) => {
      return apiRequest(`/attendance/student-subject-breakdown/${studentId}`);
    },

    getStudentCalendar: async (studentId: number, year: number, month: number) => {
      return apiRequest(`/student-calendar/${studentId}?year=${year}&month=${month}`);
    },

    getMyCalendar: async (year: number, month: number) => {
      return apiRequest(`/student-calendar/me?year=${year}&month=${month}`);
    },
  },



  // Classes methods (legacy wrapper around subjects)
  classes: {
    getAll: async (): Promise<Subject[]> => {
      const response = await apiRequest('/classes');
      return (response as unknown[]).map((cls: Record<string, unknown>) => ({
        id: cls.id?.toString() || '',
        name: cls.name?.toString() || '',
        code: cls.code?.toString() || '',
        description: cls.description?.toString(),
        credits: cls.credits ? Number(cls.credits) : undefined,
        faculty_id: cls.faculty_id !== undefined ? Number(cls.faculty_id) : undefined,
      }));
    },

    getById: async (id: string): Promise<Subject> => {
      const response = await apiRequest(`/classes/${id}`);
      return {
        id: response.id.toString(),
        name: response.name,
        code: response.code || '',
        description: response.description,
        credits: response.credits ? Number(response.credits) : undefined,
        faculty_id: response.faculty_id !== undefined ? Number(response.faculty_id) : undefined,
      } as Subject;
    },

    create: async (classData: Omit<Subject, 'id'>) => {
      const response = await apiRequest('/classes', {
        method: 'POST',
        body: JSON.stringify({
          name: classData.name,
          code: classData.code,
          description: classData.description,
          credits: classData.credits,
          faculty_id: classData.faculty_id,
        }),
      });
      return {
        id: response.id.toString(),
        name: response.name,
        code: response.code || '',
        description: response.description,
        credits: response.credits ? Number(response.credits) : undefined,
        faculty_id: response.faculty_id !== undefined ? Number(response.faculty_id) : undefined,
      } as Subject;
    },

    update: async (id: string, classData: Partial<Subject>) => {
      const updateData: Record<string, unknown> = {};
      if (classData.name) updateData.name = classData.name;
      if (classData.code) updateData.code = classData.code;
      if (classData.description) updateData.description = classData.description;
      if (classData.credits !== undefined) updateData.credits = classData.credits;
      if (classData.faculty_id !== undefined) updateData.faculty_id = classData.faculty_id;

      const response = await apiRequest(`/classes/${id}`, {
        method: 'PUT',
        body: JSON.stringify(updateData),
      });

      return {
        id: response.id.toString(),
        name: response.name,
        code: response.code || '',
        description: response.description,
        credits: response.credits ? Number(response.credits) : undefined,
        faculty_id: response.faculty_id !== undefined ? Number(response.faculty_id) : undefined,
      } as Subject;
    },

    delete: async (id: string): Promise<void> => {
      await apiRequest(`/classes/${id}`, { method: 'DELETE' });
    },
  },

  // Face Recognition methods (docs/system/face-verification.md)
  faceRecognition: {
    /** Public face policy (what the check-in / enrolment UI must collect). */
    getPolicy: async (): Promise<FacePublicPolicy> => {
      return apiRequest('/face-recognition/policy');
    },

    /** Single-use liveness challenge. Create it right before capturing. */
    createChallenge: async (opts: {
      purpose: FaceChallengePurpose;
      sessionId?: number | null;
      subjectId?: number | string | null;
      scheduleId?: number | null;
    }): Promise<FaceChallenge> => {
      const subjectId = opts.subjectId !== undefined && opts.subjectId !== null && opts.subjectId !== '' ? Number(opts.subjectId) : undefined;
      return apiRequest('/face-recognition/challenge', {
        method: 'POST',
        body: JSON.stringify(
          compact({
            purpose: opts.purpose,
            session_id: opts.sessionId ?? undefined,
            subject_id: Number.isFinite(subjectId) ? subjectId : undefined,
            schedule_id: opts.scheduleId ?? undefined,
          })
        ),
      });
    },

    /**
     * Student self check-in. Send the captured burst (`frames`, unmirrored JPEG base64) with the
     * challenge id and presence code. The server picks the open session and computes the status;
     * business rejections come back as HTTP 200 + `success:false` + `code`.
     * Second argument: a subject id (legacy) or the target/extras object.
     */
    markAttendance: async (
      frames: string | string[],
      target:
        | string
        | {
            subjectId?: string | number;
            sessionId?: number | null;
            scheduleId?: number | null;
            challengeId?: string | null;
            presenceCode?: string | null;
          }
    ): Promise<FaceCheckinResult> => {
      const t = typeof target === 'string' ? { subjectId: target } : target;
      const subjectId = t.subjectId !== undefined && t.subjectId !== '' ? Number(t.subjectId) : undefined;
      const frameList = Array.isArray(frames) ? frames : [frames];
      const challengeId = 'challengeId' in t ? t.challengeId : undefined;
      const presenceCode = 'presenceCode' in t ? t.presenceCode : undefined;
      const response = await apiRequest('/face-recognition/mark-attendance', {
        method: 'POST',
        body: JSON.stringify(
          compact({
            frames: frameList,
            subject_id: Number.isFinite(subjectId) ? subjectId : undefined,
            session_id: t.sessionId ?? undefined,
            schedule_id: t.scheduleId ?? undefined,
            challenge_id: challengeId || undefined,
            presence_code: presenceCode ? presenceCode.trim() : undefined,
          })
        ),
      });
      const success = !!response?.success;
      return {
        success,
        message: response?.message || '',
        code: response?.code,
        current_status: response?.current_status ?? null,
        status: response?.status ?? null,
        session_id: response?.session_id ?? null,
        subject_id: response?.subject_id ?? null,
        window_state: response?.window_state ?? null,
        opens_at: response?.opens_at ?? null,
        closes_at: response?.closes_at ?? null,
        attendanceMarked: success && response?.attendance_marked !== false,
        studentId: response?.student_id?.toString(),
        confidenceScore: response?.confidence_score,
        quality_issues: Array.isArray(response?.quality_issues) ? response.quality_issues : null,
        retry_after_seconds: typeof response?.retry_after_seconds === 'number' ? response.retry_after_seconds : null,
      };
    },

    /** Try the student's own face registration (same photos and `checkin` challenge as a check-in). */
    testFace: async (frames: string[], challengeId?: string | null): Promise<FaceTestResult> => {
      return apiRequest('/face-recognition/test', {
        method: 'POST',
        body: JSON.stringify(compact({ frames, challenge_id: challengeId || undefined })),
      });
    },

    /** Where the student's running check-in is in the line for the face engine. */
    getCheckinProgress: async (): Promise<CheckinProgress> => {
      return apiRequest('/face-recognition/checkin-progress');
    },

    /** The logged-in student's enrolment state. */
    getEnrollment: async (): Promise<FaceEnrollmentStatus> => {
      return apiRequest('/face-recognition/enrollment');
    },

    /**
     * Enrol the logged-in student's face (front/left/right frames + consent + enrolment
     * challenge). Throws on rejection; read `parseApiError(err).code` (`already_enrolled`,
     * `enrolment_locked`, `consent_required`, `challenge_invalid`, `low_quality`,
     * `pose_coverage`, `spoof_suspected`, `duplicate_face`, `liveness_unavailable`, ...).
     */
    enroll: async (images: string[], opts: { consent: boolean; challengeId?: string | null }): Promise<FaceEnrollResult> => {
      const response = await apiRequest('/face-recognition/register-face-multi', {
        method: 'POST',
        body: JSON.stringify(compact({ images, consent: opts.consent, challenge_id: opts.challengeId || undefined })),
      });
      return { success: !!response?.success, message: response?.message || '', details: response?.details };
    },

    /** Delete the logged-in student's face data (re-enrolling then needs an admin reset). */
    deleteMyFace: async (): Promise<{ success: boolean; message: string }> => {
      const response = await apiRequest('/face-recognition/my-face', { method: 'DELETE' });
      return { success: !!response?.success, message: response?.message || '' };
    },

    /** Verifies the captured face against the logged-in user's saved embedding. */
    verifyIdentity: async (imageData: string): Promise<{ matched: boolean; message?: string; [key: string]: unknown }> => {
      const response = await apiRequest('/face-recognition/verify-identity', {
        method: 'POST',
        body: JSON.stringify({ image_data: imageData }),
      });
      return { ...(response || {}), matched: !!response?.matched, message: response?.message };
    },

    registerFace: async (imageData: string | string[] | { image_data: string | string[] }) => {
      let requestBody: Record<string, unknown>;
      if (typeof imageData === 'string') {
        requestBody = { image_data: imageData };
      } else if (Array.isArray(imageData)) {
        requestBody = { image_data: imageData };
      } else {
        requestBody = imageData;
      }
      const response = await apiRequest('/face-recognition/register-face', {
        method: 'POST',
        body: JSON.stringify(requestBody),
      });
      return {
        success: response.success,
        message: response.message,
        details: response.details,
      };
    },

    registerFaceMulti: async (images: string[], opts: { consent?: boolean; challengeId?: string | null } = {}) => {
      const response = await apiRequest('/face-recognition/register-face-multi', {
        method: 'POST',
        body: JSON.stringify(compact({ images, consent: opts.consent, challenge_id: opts.challengeId || undefined })),
      });
      return {
        success: response.success,
        message: response.message,
        details: response.details,
      };
    },

    verifyFace: async (imageData: string) => {
      const response = await apiRequest('/face-recognition/verify-face', {
        method: 'POST',
        body: JSON.stringify({ image_data: imageData }),
      });
      return {
        valid: response.valid,
        message: response.message,
      };
    },

    getMyAttendance: async () => {
      const response = await apiRequest('/face-recognition/my-attendance');
      return (response as unknown[]).map((record: Record<string, unknown>) => ({
        id: record.id?.toString() || '',
        studentId: record.student_id?.toString() || '',
        subjectId: record.subject_id?.toString() || '',
        date: record.date?.toString() || '',
        status: (record.status?.toString() || 'absent') as Attendance['status'],
        confidenceScore: (record.confidence_score as number) || 0,
        markedBy: record.marked_by?.toString() || '',
      }));
    },

    detectFaces: async (imageData: string) => {
      const response = await apiRequest('/face-recognition/detect-faces', {
        method: 'POST',
        body: JSON.stringify({ image_data: imageData }),
      });
      return {
        success: response.success,
        message: response.message,
        faces_detected: response.faces_detected,
        faces: response.faces,
        feedback: response.feedback,
        ready_for_capture: response.ready_for_capture,
      };
    },
  },

  // Subjects methods
  subjects: {
    getAll: async (facultyId?: number) => {
      // Use trailing slash to avoid 307 redirect (which can drop Authorization header across proxy)
      const params = facultyId ? `?faculty_id=${facultyId}` : '';
      return apiRequest(`/subjects/${params}`);
    },

    getByFaculty: async (facultyId: number) => {
      return apiRequest(`/subjects/by-faculty?faculty_id=${facultyId}`);
    },

    getByFacultySemester: async (facultyId: number, semester?: number) => {
      const params = new URLSearchParams({ faculty_id: facultyId.toString() });
      if (semester) params.append('semester', semester.toString());
      return apiRequest(`/subjects/by-faculty-semester?${params}`);
    },

    create: async (subjectData: {
      name: string;
      code: string;
      description?: string;
      credits?: number;
      faculty_id?: number;
      class_schedule?: Record<string, unknown>;
    }) => {
      return apiRequest('/subjects/', {
        method: 'POST',
        body: JSON.stringify(subjectData),
      });
    },

    getById: async (subjectId: number) => {
      return apiRequest(`/subjects/${subjectId}`);
    },

    delete: async (subjectId: number) => {
      return apiRequest(`/subjects/${subjectId}`, { method: 'DELETE' });
    },
  },

  // Enhanced attendance methods for admins
  attendanceAdmin: {
    /** Same contract as `api.attendance.getStudentsBySubject`. */
    getStudentsBySubject: async (
      facultyId: number,
      semester: number,
      subjectId: number,
      date?: string,
      slot: { sessionId?: number | null; startTime?: string | null } = {}
    ) => {
      const params = new URLSearchParams({
        faculty_id: facultyId.toString(),
        semester: semester.toString(),
        subject_id: subjectId.toString(),
      });
      if (date) params.append('date', date);
      appendIfDefined(params, 'session_id', slot.sessionId);
      appendIfDefined(params, 'start_time', slot.startTime);
      return apiRequest(`/attendance/students-by-subject?${params}`);
    },

    /** Same contract as `api.attendance.markBulk`. */
    markBulkAttendance: async (attendanceData: {
      subject_id: number;
      date?: string;
      session_id?: number;
      start_time?: string;
      faculty_id?: number;
      semester?: number;
      students: Array<{ student_id: number; status: string; reason?: string }>;
    } & RegisterSubmitOptions): Promise<RegisterResult> => {
      return apiRequest('/attendance/mark-bulk', {
        method: 'POST',
        body: JSON.stringify(compact(attendanceData)),
      });
    },
  },

  // Faculties methods
  faculties: {
    getAll: async () => apiRequest('/faculties/'),
    create: async (facultyData: { name: string; code: string; description?: string }) =>
      apiRequest('/faculties/', { method: 'POST', body: JSON.stringify(facultyData) }),
    update: async (facultyId: number, changes: { duration_semesters: number }): Promise<Faculty> =>
      apiRequest(`/faculties/${facultyId}`, { method: 'PATCH', body: JSON.stringify(changes) }),
    getCascadePreview: async (facultyId: number) => 
      apiRequest(`/faculties/${facultyId}/cascade-preview`),
    delete: async (facultyId: number, force: boolean = false) => 
      apiRequest(`/faculties/${facultyId}?force=${force}`, { method: 'DELETE' }),
  },

  /** Moving a faculty's classes up a semester; the last one graduates. */
  promotions: {
    getPlan: async (facultyId: number): Promise<PromotionPlan> => apiRequest(`/promotions/${facultyId}`),
    getStudents: async (
      facultyId: number,
      params: { semester: number; search?: string; skip?: number; limit?: number },
    ): Promise<{ total: number; students: PromotionStudent[] }> => {
      const query = new URLSearchParams({
        semester: String(params.semester),
        skip: String(params.skip ?? 0),
        limit: String(params.limit ?? 50),
      });
      if (params.search) query.set('search', params.search);
      return apiRequest(`/promotions/${facultyId}/students?${query}`);
    },
    promote: async (
      facultyId: number,
      body: { repeating_student_ids: number[]; expected_students: number; accepted_warnings: string[] },
    ): Promise<{ promoted: number; graduated: number; repeating: number }> =>
      apiRequest(`/promotions/${facultyId}`, { method: 'POST', body: JSON.stringify(body) }),
  },

  /** Marks, publishing and grades. Changes return the sheet as it is afterwards. */
  results: {
    getClasses: async (
      params: Record<string, string | number | undefined>,
    ): Promise<{ term_id: number | null; terms: { id: number; name: string }[]; total: number; classes: ResultClass[] }> => {
      const query = new URLSearchParams();
      Object.entries(params).forEach(([name, value]) => value !== undefined && query.set(name, String(value)));
      return apiRequest(`/results/classes?${query}`);
    },
    getSheet: async ({ term_id, faculty_id, semester, subject_id }: ResultClassRef): Promise<ResultSheet> =>
      apiRequest(`/results/sheet?term_id=${term_id}&faculty_id=${faculty_id}&semester=${semester}&subject_id=${subject_id}`),
    saveMarks: async (target: ResultClassRef, entries: MarkEntry[]): Promise<ResultSheet> =>
      apiRequest('/results/sheet', { method: 'PUT', body: JSON.stringify({ ...target, entries }) }),
    submit: async (target: ResultClassRef): Promise<ResultSheet> =>
      apiRequest('/results/sheet/submit', { method: 'POST', body: JSON.stringify(target) }),
    publish: async (target: ResultClassRef): Promise<ResultSheet> =>
      apiRequest('/results/sheet/publish', { method: 'POST', body: JSON.stringify(target) }),
    sendBack: async (target: ResultClassRef, reason: string): Promise<ResultSheet> =>
      apiRequest('/results/sheet/return', { method: 'POST', body: JSON.stringify({ ...target, reason }) }),
    getMine: async (): Promise<StudentRecord> => apiRequest('/results/me'),
    getForStudent: async (studentId: number | string): Promise<StudentRecord> =>
      apiRequest(`/results/students/${studentId}`),
    getUnpassed: async (
      params: { search?: string; faculty_id?: string; registered?: boolean; skip?: number; limit?: number },
    ): Promise<{ total: number; items: UnpassedSubject[] }> => {
      const query = new URLSearchParams();
      Object.entries(params).forEach(([name, value]) => value !== undefined && value !== '' && query.set(name, String(value)));
      return apiRequest(`/results/retakes?${query}`);
    },
    getRetakeClasses: async (subjectId: number): Promise<(ResultClassRef & { term_name: string; faculty_name: string })[]> =>
      apiRequest(`/results/retakes/classes?subject_id=${subjectId}`),
    registerRetake: async (studentId: number, target: ResultClassRef): Promise<{ id: number }> =>
      apiRequest('/results/retakes', { method: 'POST', body: JSON.stringify({ ...target, student_id: studentId }) }),
    cancelRetake: async (retakeId: number): Promise<void> => apiRequest(`/results/retakes/${retakeId}`, { method: 'DELETE' }),
    getGradingRules: async (): Promise<GradingRules> => apiRequest('/results/grading-rules'),
    updateGradingRules: async (rules: GradingRules): Promise<GradingRules> =>
      apiRequest('/results/grading-rules', { method: 'PUT', body: JSON.stringify(rules) }),
  },

  /** Leave of students and teachers. */
  leave: {
    getMine: async (skip: number, limit: number): Promise<MyLeavePage> => apiRequest(`/leave/me?skip=${skip}&limit=${limit}`),
    request: async (leave: Pick<LeaveRequest, 'leave_type' | 'start_date' | 'end_date' | 'reason'>): Promise<{ id: number }> =>
      apiRequest('/leave', { method: 'POST', body: JSON.stringify(leave) }),
    withdraw: async (leaveId: number): Promise<void> => apiRequest(`/leave/${leaveId}/withdraw`, { method: 'POST' }),
    getAll: async (
      params: Record<string, string | number | undefined>,
    ): Promise<{ total: number; pending: number; requests: PersonLeave[] }> => {
      const query = new URLSearchParams();
      Object.entries(params).forEach(([name, value]) => value !== undefined && query.set(name, String(value)));
      return apiRequest(`/leave?${query}`);
    },
    get: async (leaveId: number): Promise<LeaveDetail> => apiRequest(`/leave/${leaveId}`),
    decide: async (leaveId: number, approve: boolean, note: string): Promise<LeaveResult> =>
      apiRequest(`/leave/${leaveId}/decision`, { method: 'POST', body: JSON.stringify({ approve, note }) }),
    /** Take back approved leave; what it excused counts as absent again. */
    cancel: async (leaveId: number, reason: string): Promise<LeaveResult> =>
      apiRequest(`/leave/${leaveId}/cancel`, { method: 'POST', body: JSON.stringify({ reason }) }),
  },

  /** Fees of classes, students' accounts and payments received. */
  fees: {
    getAll: async (params: Record<string, string | number | undefined>): Promise<FeePage> => apiRequest(withQuery('/fees', definedParams(params))),
    add: async (fee: FeeValues & { term_id: number; faculty_ids: number[]; semesters: number[] }): Promise<{ added: number }> =>
      apiRequest('/fees', { method: 'POST', body: JSON.stringify(fee) }),
    change: async (id: number, fee: FeeValues): Promise<void> => apiRequest(`/fees/${id}`, { method: 'PUT', body: JSON.stringify(fee) }),
    remove: async (id: number): Promise<void> => apiRequest(`/fees/${id}`, { method: 'DELETE' }),
    /** Charges everyone in the class who isn't charged yet. */
    charge: async (id: number): Promise<{ charged: number }> => apiRequest(`/fees/${id}/charge`, { method: 'POST' }),
    undoCharges: async (id: number, reason: string): Promise<{ cancelled: number }> =>
      apiRequest(`/fees/${id}/undo`, { method: 'POST', body: JSON.stringify({ reason }) }),
    getStudents: async (params: Record<string, string | number | undefined>): Promise<FeeStudentsPage> =>
      apiRequest(withQuery('/fees/students', definedParams(params))),
    getAccount: async (studentId: number): Promise<FeeAccount> => apiRequest(`/fees/students/${studentId}`),
    /** 409 `more_than_owed` when a discount is larger than the debt, unless `allow_credit`. */
    adjust: async (
      studentId: number,
      entry: { kind: 'charge' | 'discount'; description: string; amount: number; due_on: string | null; allow_credit: boolean },
    ): Promise<{ id: number }> => apiRequest(`/fees/students/${studentId}/charges`, { method: 'POST', body: JSON.stringify(entry) }),
    cancelCharge: async (id: number, reason: string): Promise<void> =>
      apiRequest(`/fees/charges/${id}/cancel`, { method: 'POST', body: JSON.stringify({ reason }) }),
    /** Sending the same `request_id` again records nothing new. 409 `more_than_owed` unless `allow_credit`. */
    pay: async (
      studentId: number,
      payment: Pick<FeePayment, 'amount' | 'method' | 'reference' | 'paid_on'> & { request_id: string; allow_credit: boolean },
    ): Promise<{ id: number; receipt_no: number }> =>
      apiRequest(`/fees/students/${studentId}/payments`, { method: 'POST', body: JSON.stringify(payment) }),
    cancelPayment: async (id: number, reason: string): Promise<void> =>
      apiRequest(`/fees/payments/${id}/cancel`, { method: 'POST', body: JSON.stringify({ reason }) }),
    getPayments: async (params: Record<string, string | number | undefined>): Promise<FeePaymentsPage> =>
      apiRequest(withQuery('/fees/payments', definedParams(params))),
    getReceipt: async (id: number, own: boolean): Promise<FeePayment & { student: FeeStudentInfo }> =>
      apiRequest(`/fees/${own ? 'me/' : ''}payments/${id}`),
    getMine: async (): Promise<FeeAccount> => apiRequest('/fees/me'),
  },

  /** For the office: who may see a student's records. `getMine` is the student's own list. */
  guardians: {
    getMine: async (): Promise<Guardian[]> => apiRequest('/guardians/me'),
    getForStudent: async (studentId: number): Promise<Guardian[]> => apiRequest(`/guardians/students/${studentId}`),
    /** 409 `guardian_exists` when the email is already a guardian's, unless `use_existing`. */
    add: async (
      studentId: number, guardian: Pick<Guardian, 'full_name' | 'email' | 'relation'> & { use_existing: boolean },
    ): Promise<GuardianSetup & { id: number }> =>
      apiRequest(`/guardians/students/${studentId}`, { method: 'POST', body: JSON.stringify(guardian) }),
    newSetupLink: async (id: number): Promise<GuardianSetup> => apiRequest(`/guardians/${id}/setup-link`, { method: 'POST' }),
    remove: async (id: number): Promise<void> => apiRequest(`/guardians/${id}`, { method: 'DELETE' }),
  },

  /** Applying to the university. The first four work without an account. */
  library: {
    getBooks: async (params: Record<string, string | number | undefined>): Promise<{ total: number; categories: string[]; books: Book[] }> =>
      apiRequest(withQuery('/library/books', definedParams(params))),
    getBook: async (id: number): Promise<Book & { copy_list: BookCopy[] }> => apiRequest(`/library/books/${id}`),
    /** The copies get the next free numbers (`count`) or these `numbers`. */
    addBook: async (book: BookValues & { count?: number; numbers?: string[] }): Promise<{ id: number; numbers: string[] }> =>
      apiRequest('/library/books', { method: 'POST', body: JSON.stringify(book) }),
    changeBook: async (id: number, book: BookValues): Promise<void> => apiRequest(`/library/books/${id}`, { method: 'PUT', body: JSON.stringify(book) }),
    removeBook: async (id: number): Promise<void> => apiRequest(`/library/books/${id}`, { method: 'DELETE' }),
    addCopies: async (id: number, copies: { count?: number; numbers?: string[] }): Promise<{ numbers: string[] }> =>
      apiRequest(`/library/books/${id}/copies`, { method: 'POST', body: JSON.stringify(copies) }),
    setCopyStatus: async (id: number, status: BookCopy['status']): Promise<void> =>
      apiRequest(`/library/copies/${id}`, { method: 'PUT', body: JSON.stringify({ status }) }),
    removeCopy: async (id: number): Promise<void> => apiRequest(`/library/copies/${id}`, { method: 'DELETE' }),
    findBorrowers: async (search: string): Promise<Borrower[]> =>
      (await apiRequest(withQuery('/library/borrowers', definedParams({ search })))).borrowers,
    getBorrower: async (userId: number): Promise<Borrower & { limit: number; loans: Loan[] }> => apiRequest(`/library/borrowers/${userId}`),
    getLoans: async (
      params: Record<string, string | number | undefined>,
    ): Promise<{ total: number; open: number; overdue: number; loans: (Loan & { borrower: Borrower })[] }> =>
      apiRequest(withQuery('/library/loans', definedParams(params))),
    lend: async (userId: number, number: string): Promise<{ id: number; due_on: string }> =>
      apiRequest('/library/loans', { method: 'POST', body: JSON.stringify({ user_id: userId, number }) }),
    renew: async (loanId: number): Promise<{ due_on: string }> => apiRequest(`/library/loans/${loanId}/renew`, { method: 'POST' }),
    reportLost: async (loanId: number, body: { amount: number; note: string | null }): Promise<void> =>
      apiRequest(`/library/loans/${loanId}/lost`, { method: 'POST', body: JSON.stringify(body) }),
    /** 409 `fine_due` when it is late, until `fine` says what to do. */
    takeBack: async (body: { number: string; fine?: 'charge' | 'waive'; note?: string | null }): Promise<ReturnedBook> =>
      apiRequest('/library/returns', { method: 'POST', body: JSON.stringify(body) }),
    getMine: async (): Promise<MyLoans> => apiRequest('/library/me'),
    renewOwn: async (loanId: number): Promise<{ due_on: string }> => apiRequest(`/library/me/loans/${loanId}/renew`, { method: 'POST' }),
    getRules: async (): Promise<LibraryRules> => apiRequest('/library/rules'),
    saveRules: async (rules: LibraryRules): Promise<void> => apiRequest('/library/rules', { method: 'PUT', body: JSON.stringify(rules) }),
  },
  hostel: {
    getAll: async (): Promise<HostelSummary[]> => (await apiRequest('/hostels')).hostels,
    get: async (id: number): Promise<Hostel & { room_list: HostelRoom[] }> => apiRequest(`/hostels/${id}`),
    save: async (id: number | null, hostel: Omit<Hostel, 'id'>): Promise<{ id: number }> =>
      apiRequest(id === null ? '/hostels' : `/hostels/${id}`, { method: id === null ? 'POST' : 'PUT', body: JSON.stringify(hostel) }),
    remove: async (id: number): Promise<void> => apiRequest(`/hostels/${id}`, { method: 'DELETE' }),
    addRooms: async (hostelId: number, rooms: RoomValues & { numbers: string[] }): Promise<{ added: number }> =>
      apiRequest(`/hostels/${hostelId}/rooms`, { method: 'POST', body: JSON.stringify(rooms) }),
    changeRoom: async (id: number, room: RoomValues & Pick<HostelRoom, 'number' | 'in_use'>): Promise<void> =>
      apiRequest(`/hostels/rooms/${id}`, { method: 'PUT', body: JSON.stringify(room) }),
    removeRoom: async (id: number): Promise<void> => apiRequest(`/hostels/rooms/${id}`, { method: 'DELETE' }),
    findStudents: async (search: string): Promise<HostelStudent[]> =>
      (await apiRequest(withQuery('/hostels/students', definedParams({ search })))).students,
    getStays: async (params: Record<string, string | number | undefined>): Promise<{ total: number; stays: HostelResident[] }> =>
      apiRequest(withQuery('/hostels/stays', definedParams(params))),
    givePlace: async (studentId: number, roomId: number, movedIn: string): Promise<{ id: number }> =>
      apiRequest('/hostels/stays', { method: 'POST', body: JSON.stringify({ student_id: studentId, room_id: roomId, moved_in: movedIn }) }),
    move: async (stayId: number, roomId: number, on: string): Promise<void> =>
      apiRequest(`/hostels/stays/${stayId}/move`, { method: 'POST', body: JSON.stringify({ room_id: roomId, on }) }),
    /** Moves out, or cancels a place that hasn't begun. */
    endStay: async (stayId: number, on: string): Promise<void> => apiRequest(`/hostels/stays/${stayId}/end`, { method: 'POST', body: JSON.stringify({ on }) }),
    getBills: async (params: Record<string, string | number | undefined>): Promise<{ total: number; bills: HostelBill[] }> =>
      apiRequest(withQuery('/hostels/bills', definedParams(params))),
    /** Whom charging the month would reach now; `due_on` is set when others are already charged. */
    previewBill: async (hostelId: number, month: string): Promise<{ students: number; amount: number; due_on: string | null }> =>
      apiRequest(withQuery('/hostels/bills/preview', definedParams({ hostel_id: hostelId, month }))),
    charge: async (bill: { hostel_id: number; month: string; due_on: string }): Promise<{ charged: number }> =>
      apiRequest('/hostels/bills', { method: 'POST', body: JSON.stringify(bill) }),
    undoBill: async (id: number, reason: string): Promise<{ cancelled: number }> =>
      apiRequest(`/hostels/bills/${id}/undo`, { method: 'POST', body: JSON.stringify({ reason }) }),
    getMine: async (): Promise<{
      place: (HostelStay & Pick<Hostel, 'address' | 'warden_name' | 'warden_phone'>) | null;
      history: HostelStay[];
    }> => apiRequest('/hostels/me'),
  },

  /** Name, address and logo of the university; reading is public. */
  university: {
    get: async (): Promise<University> => apiRequest('/university', { skipAuth: true }),
    logoUrl: (logoAt: string) => `${API_BASE}/university/logo?v=${encodeURIComponent(logoAt)}`,
    save: async (words: UniversityWords): Promise<University> => apiRequest('/university', { method: 'PUT', body: JSON.stringify(words) }),
    setLogo: async (file: File): Promise<University> => {
      const form = new FormData();
      form.set('file', file);
      return apiRequest('/university/logo', { method: 'PUT', body: form });
    },
    removeLogo: async (): Promise<University> => apiRequest('/university/logo', { method: 'DELETE' }),
  },
  idCards: {
    getStudents: async (params: Record<string, number | undefined>): Promise<IdCardsPage> => apiRequest(withQuery('/id-cards/students', definedParams(params))),
    getStaff: async (params: Record<string, number | undefined>): Promise<IdCardsPage> => apiRequest(withQuery('/id-cards/staff', definedParams(params))),
  },

  /** Staff records, contracts and salaries. */
  hr: {
    getStaff: async (params: Record<string, string | number | undefined>): Promise<{ total: number; staff: StaffRow[]; teachers_without_record: number }> =>
      apiRequest(withQuery('/hr/staff', definedParams(params))),
    findAccounts: async (search: string): Promise<StaffAccountOption[]> =>
      (await apiRequest(withQuery('/hr/accounts', definedParams({ search })))).accounts,
    get: async (id: number): Promise<StaffRecord> => apiRequest(`/hr/staff/${id}`),
    /** Either `user_id` or `full_name`. */
    add: async (staff: StaffDetails & { user_id: number | null; full_name: string | null }): Promise<{ id: number }> =>
      apiRequest('/hr/staff', { method: 'POST', body: JSON.stringify(staff) }),
    addTeachers: async (): Promise<{ added: number }> => apiRequest('/hr/staff/teachers', { method: 'POST' }),
    change: async (id: number, staff: StaffDetails & { full_name: string | null }): Promise<void> =>
      apiRequest(`/hr/staff/${id}`, { method: 'PUT', body: JSON.stringify(staff) }),
    remove: async (id: number): Promise<void> => apiRequest(`/hr/staff/${id}`, { method: 'DELETE' }),
    getPhoto: async (id: number): Promise<Blob> => apiRequest(`/hr/staff/${id}/photo`, { asBlob: true }),
    /** `photo`: a data URL. */
    setPhoto: async (id: number, photo: string): Promise<{ photo_at: string }> =>
      apiRequest(`/hr/staff/${id}/photo`, { method: 'PUT', body: JSON.stringify({ photo }) }),
    linkAccount: async (id: number, userId: number): Promise<void> =>
      apiRequest(`/hr/staff/${id}/account`, { method: 'POST', body: JSON.stringify({ user_id: userId }) }),
    addContract: async (staffId: number, contract: ContractValues): Promise<{ id: number }> =>
      apiRequest(`/hr/staff/${staffId}/contracts`, { method: 'POST', body: JSON.stringify(contract) }),
    changeContract: async (id: number, contract: ContractValues): Promise<void> =>
      apiRequest(`/hr/contracts/${id}`, { method: 'PUT', body: JSON.stringify(contract) }),
    removeContract: async (id: number): Promise<void> => apiRequest(`/hr/contracts/${id}`, { method: 'DELETE' }),
    recordLeave: async (staffId: number, leave: Pick<LeaveRequest, 'leave_type' | 'start_date' | 'end_date' | 'reason'>): Promise<{ id: number }> =>
      apiRequest(`/hr/staff/${staffId}/leave`, { method: 'POST', body: JSON.stringify(leave) }),
    cancelLeave: async (staffId: number, leaveId: number, reason: string): Promise<void> =>
      apiRequest(`/hr/staff/${staffId}/leave/${leaveId}/cancel`, { method: 'POST', body: JSON.stringify({ reason }) }),
    getAllowance: async (): Promise<LeaveAllowance> => apiRequest('/hr/leave-allowance'),
    saveAllowance: async (allowance: LeaveAllowance): Promise<LeaveAllowance> =>
      apiRequest('/hr/leave-allowance', { method: 'PUT', body: JSON.stringify(allowance) }),
    getMonths: async (skip: number, limit: number): Promise<{ total: number; runs: (SalaryMonth & { people: number | null; net: number | null })[] }> =>
      apiRequest(`/hr/salaries?skip=${skip}&limit=${limit}`),
    startMonth: async (month: string): Promise<{ id: number }> => apiRequest('/hr/salaries', { method: 'POST', body: JSON.stringify({ month }) }),
    getMonth: async (id: number, params: Record<string, string | number | undefined>): Promise<SalaryMonthDetail> =>
      apiRequest(withQuery(`/hr/salaries/${id}`, definedParams(params))),
    removeMonth: async (id: number): Promise<void> => apiRequest(`/hr/salaries/${id}`, { method: 'DELETE' }),
    addExtra: async (monthId: number, extra: PayItem & { staff_id: number }): Promise<{ id: number }> =>
      apiRequest(`/hr/salaries/${monthId}/extras`, { method: 'POST', body: JSON.stringify(extra) }),
    removeExtra: async (id: number): Promise<void> => apiRequest(`/hr/extras/${id}`, { method: 'DELETE' }),
    /** 409 `total_changed` when `net` isn't the total any more. */
    finishMonth: async (id: number, net: number): Promise<{ payslips: number }> =>
      apiRequest(`/hr/salaries/${id}/finish`, { method: 'POST', body: JSON.stringify({ net }) }),
    reopenMonth: async (id: number): Promise<void> => apiRequest(`/hr/salaries/${id}/reopen`, { method: 'POST' }),
    setPaid: async (id: number, paidOn: string | null): Promise<void> =>
      apiRequest(`/hr/salaries/${id}/paid`, { method: 'PUT', body: JSON.stringify({ paid_on: paidOn }) }),
    getTransfers: async (id: number): Promise<{ number: string; name: string; bank_name: string | null; bank_account: string | null; net: number }[]> =>
      (await apiRequest(`/hr/salaries/${id}/transfers`)).transfers,
    getPayslip: async (id: number, own: boolean): Promise<Payslip> => apiRequest(own ? `/hr/me/payslips/${id}` : `/hr/payslips/${id}`),
    getMine: async (): Promise<StaffRecord | null> => (await apiRequest('/hr/me')).record,
  },
  admissions: {
    getOpen: async (): Promise<OpenAdmissions> => apiRequest('/admissions/open', { skipAuth: true }),
    apply: async (application: ApplicationForm, photo: Blob, files: File[]): Promise<{ reference: string; emailed: boolean }> => {
      const form = new FormData();
      form.set('application', JSON.stringify(application));
      form.set('photo', photo, 'photo.jpg');
      files.forEach((file) => form.append('files', file));
      return apiRequest('/admissions/apply', { method: 'POST', body: form, skipAuth: true });
    },
    getStatus: async (own: { reference: string; email: string }): Promise<OwnApplication> =>
      apiRequest('/admissions/status', { method: 'POST', body: JSON.stringify(own), skipAuth: true }),
    withdraw: async (own: { reference: string; email: string }): Promise<void> =>
      apiRequest('/admissions/withdraw', { method: 'POST', body: JSON.stringify(own), skipAuth: true }),

    getRounds: async (): Promise<{ total: number; rounds: AdmissionRound[] }> => apiRequest('/admissions/rounds?limit=100'),
    saveRound: async (id: number | null, round: AdmissionRoundInput): Promise<{ id: number }> =>
      apiRequest(id === null ? '/admissions/rounds' : `/admissions/rounds/${id}`, { method: id === null ? 'POST' : 'PUT', body: JSON.stringify(round) }),
    removeRound: async (id: number): Promise<void> => apiRequest(`/admissions/rounds/${id}`, { method: 'DELETE' }),
    getApplications: async (params: Record<string, string | number | undefined>): Promise<{ total: number; applications: ApplicationRow[] }> =>
      apiRequest(withQuery('/admissions/applications', definedParams(params))),
    getApplication: async (id: number): Promise<ApplicationDetail> => apiRequest(`/admissions/applications/${id}`),
    getPhoto: async (id: number): Promise<Blob> => apiRequest(`/admissions/applications/${id}/photo`, { asBlob: true }),
    downloadFile: async (id: number): Promise<Blob> => apiRequest(`/admissions/files/${id}`, { asBlob: true }),
    /** 409 `no_seats_left` when accepting beyond the seats, unless `over_seats`. */
    decide: async (id: number, body: { decision: AdmissionDecision; note: string | null; over_seats?: boolean }): Promise<void> =>
      apiRequest(`/admissions/applications/${id}/decision`, { method: 'POST', body: JSON.stringify(body) }),
    enroll: async (id: number): Promise<EnrolledApplicant> => apiRequest(`/admissions/applications/${id}/enroll`, { method: 'POST' }),
  },

  /** The guardian portal. Guardians may call nothing else but `auth`. */
  guardian: {
    getStudents: async (): Promise<GuardianStudent[]> => apiRequest('/guardian/students'),
    setEmailUpdates: async (studentId: number, on: boolean): Promise<{ email_updates: boolean }> =>
      apiRequest(`/guardian/students/${studentId}/email-updates`, { method: 'PUT', body: JSON.stringify({ on }) }),
    getAttendance: async (studentId: number): Promise<GuardianAttendance> => apiRequest(`/guardian/students/${studentId}/attendance`),
    getRecords: async (
      studentId: number, params: Record<string, string | number | undefined>,
    ): Promise<{ total: number; records: GuardianClassRecord[] }> =>
      apiRequest(withQuery(`/guardian/students/${studentId}/attendance/records`, definedParams(params))),
    getResults: async (studentId: number): Promise<StudentRecord> => apiRequest(`/guardian/students/${studentId}/results`),
    getFees: async (studentId: number): Promise<FeeAccount> => apiRequest(`/guardian/students/${studentId}/fees`),
    getReceipt: async (studentId: number, paymentId: number): Promise<FeePayment & { student: FeeStudentInfo }> =>
      apiRequest(`/guardian/students/${studentId}/fees/payments/${paymentId}`),
  },

  /** Files and links teachers share with a class. */
  materials: {
    getClasses: async (params: Record<string, string | number | undefined>): Promise<ClassPage<'materials'>> =>
      apiRequest(withQuery('/materials/classes', definedParams(params))),
    getClass: async (c: ResultClassRef): Promise<ClassMaterials> =>
      apiRequest(`/materials?term_id=${c.term_id}&faculty_id=${c.faculty_id}&semester=${c.semester}&subject_id=${c.subject_id}`),
    getMine: async (termId?: string): Promise<MyMaterials> => apiRequest(`/materials/me${termId ? `?term_id=${termId}` : ''}`),
    /** Shares `file`, or the link in `texts.url` when there is no file. */
    add: async (
      target: ResultClassRef, texts: { title: string; description: string; url: string | null }, file: File | null,
    ): Promise<{ id: number }> => apiRequest('/materials', { method: 'POST', body: classForm(target, texts, file) }),
    change: async (id: number, texts: { title: string; description: string; url: string | null }): Promise<void> =>
      apiRequest(`/materials/${id}`, { method: 'PUT', body: JSON.stringify(texts) }),
    remove: async (id: number): Promise<void> => apiRequest(`/materials/${id}`, { method: 'DELETE' }),
    download: async (id: number): Promise<Blob> => apiRequest(`/materials/${id}/file`, { asBlob: true }),
  },

  // Work a teacher sets for a class, what students hand in, and marks
  assignments: {
    getClasses: async (params: Record<string, string | number | undefined>): Promise<ClassPage<'assignments'>> =>
      apiRequest(withQuery('/assignments/classes', definedParams(params))),
    getClass: async (c: ResultClassRef): Promise<ClassAssignments> =>
      apiRequest(`/assignments?term_id=${c.term_id}&faculty_id=${c.faculty_id}&semester=${c.semester}&subject_id=${c.subject_id}`),
    add: async (target: ResultClassRef, terms: AssignmentTerms, file: File | null): Promise<{ id: number }> =>
      apiRequest('/assignments', { method: 'POST', body: classForm(target, terms, file) }),
    change: async (id: number, terms: AssignmentTerms): Promise<void> =>
      apiRequest(`/assignments/${id}`, { method: 'PUT', body: JSON.stringify(terms) }),
    remove: async (id: number): Promise<void> => apiRequest(`/assignments/${id}`, { method: 'DELETE' }),
    getSubmissions: async (id: number): Promise<AssignmentSubmissions> => apiRequest(`/assignments/${id}/submissions`),
    getWork: async (id: number, studentId: number): Promise<{ submission: AssignmentWork | null; mark: AssignmentMark | null }> =>
      apiRequest(`/assignments/${id}/submissions/${studentId}`),
    /** `seen_submitted_at`: the `submitted_at` of the work on screen; refused when the student handed in again since. */
    mark: async (
      id: number, studentId: number, data: { marks: number | null; feedback: string; seen_submitted_at: string | null },
    ): Promise<void> => apiRequest(`/assignments/${id}/submissions/${studentId}/mark`, { method: 'PUT', body: JSON.stringify(data) }),
    /** Takes the mark back, so the student can hand in again. */
    unmark: async (id: number, studentId: number): Promise<void> =>
      apiRequest(`/assignments/${id}/submissions/${studentId}/mark`, { method: 'DELETE' }),
    getMine: async (termId?: string): Promise<MyAssignments> => apiRequest(`/assignments/me${termId ? `?term_id=${termId}` : ''}`),
    /** Replaces what was handed in before; `keep` are the ids of earlier files that stay. */
    handIn: async (id: number, work: { text: string; keep: number[]; files: File[] }): Promise<void> => {
      const form = new FormData();
      form.set('text', work.text);
      work.keep.forEach((fileId) => form.append('keep', String(fileId)));
      work.files.forEach((file) => form.append('files', file));
      return apiRequest(`/assignments/${id}/submission`, { method: 'POST', body: form });
    },
    downloadTask: async (id: number): Promise<Blob> => apiRequest(`/assignments/${id}/file`, { asBlob: true }),
    downloadWork: async (fileId: number): Promise<Blob> => apiRequest(`/assignments/files/${fileId}`, { asBlob: true }),
  },

  /** Exam timetable, rooms, seats and who may sit. */
  exams: {
    getClasses: async (params: Record<string, string | number | undefined>): Promise<ExamClassPage> => {
      const query = new URLSearchParams();
      Object.entries(params).forEach(([name, value]) => value !== undefined && query.set(name, String(value)));
      return apiRequest(`/exams/classes?${query}`);
    },
    get: async (examId: number | string): Promise<ExamDetail> => apiRequest(`/exams/${examId}`),
    save: async (
      target: ResultClassRef,
      exam: { exam_date: string; start_time: string; end_time: string; rooms: { room_id: number; invigilator_id: number | null }[] },
    ): Promise<{ id: number }> => apiRequest('/exams', { method: 'PUT', body: JSON.stringify({ ...target, ...exam }) }),
    remove: async (examId: number): Promise<void> => apiRequest(`/exams/${examId}`, { method: 'DELETE' }),
    publish: async (scope: { term_id: number; faculty_id?: number; semester?: number }): Promise<{ published: number }> =>
      apiRequest('/exams/publish', { method: 'POST', body: JSON.stringify(scope) }),
    fillSeats: async (examId: number): Promise<void> => apiRequest(`/exams/${examId}/seats`, { method: 'POST' }),
    /** `allowed: null` goes back to the attendance rule. */
    decide: async (examId: number, studentId: number, allowed: boolean | null, reason?: string): Promise<void> =>
      apiRequest(`/exams/${examId}/students/${studentId}`, { method: 'PUT', body: JSON.stringify({ allowed, reason }) }),
    getRooms: async (
      at?: { exam_date: string; start_time: string; end_time: string; exam_id?: number },
    ): Promise<ExamRoom[]> => {
      const query = new URLSearchParams();
      Object.entries(at ?? {}).forEach(([name, value]) => value !== undefined && query.set(name, String(value)));
      return apiRequest(`/exams/rooms?${query}`);
    },
    saveRoom: async (roomId: number | null, room: { name: string; capacity: number; is_active: boolean }): Promise<{ id: number }> =>
      apiRequest(roomId === null ? '/exams/rooms' : `/exams/rooms/${roomId}`, {
        method: roomId === null ? 'POST' : 'PUT', body: JSON.stringify(room),
      }),
    deleteRoom: async (roomId: number): Promise<void> => apiRequest(`/exams/rooms/${roomId}`, { method: 'DELETE' }),
    getMine: async (): Promise<MyExams> => apiRequest('/exams/me'),
    getTeaching: async (): Promise<TeacherExam[]> => apiRequest('/exams/teaching'),
  },

  // Schedules methods
  schedules: {
    /**
     * Today's classes for the logged-in student (server clock decides "today").
     * Returns just the class list; use `getStudentTodayContext` for `term_state`/`day_status`.
     */
    getStudentToday: async (): Promise<StudentTodayClass[]> => {
      const raw = await apiRequest('/schedules/student/today?envelope=true');
      return normalizeStudentToday(raw).classes;
    },

    /** Today's classes plus `term_state` and `day_status` (accepts list or object responses). */
    getStudentTodayContext: async (): Promise<StudentTodaySchedule> => {
      const raw = await apiRequest('/schedules/student/today?envelope=true');
      return normalizeStudentToday(raw);
    },

    getByFacultyAndSemester: async (facultyId: number, semester: number, dayOfWeek?: string) => {
      const params = new URLSearchParams({
        faculty_id: facultyId.toString(),
        semester: semester.toString(),
      });
      if (dayOfWeek) params.append('day_of_week', dayOfWeek);
      return apiRequest(`/schedules?${params}`);
    },

    getAll: async (filters: {
      faculty_id?: number | string;
      semester?: number | string;
      day_of_week?: string;
      /** Default: the timetable in use. */
      term_id?: number;
      academic_year?: number | string;
      is_active?: boolean | string;
      skip?: number;
      limit?: number;
    } = {}) => {
      const params = new URLSearchParams();
      if (filters.faculty_id !== undefined && filters.faculty_id !== 'all') params.append('faculty_id', String(filters.faculty_id));
      if (filters.semester !== undefined && filters.semester !== 'all') params.append('semester', String(filters.semester));
      if (filters.day_of_week && filters.day_of_week !== 'all') params.append('day_of_week', filters.day_of_week);
      if (filters.term_id) params.append('term_id', String(filters.term_id));
      if (filters.academic_year) params.append('academic_year', String(filters.academic_year));
      if (filters.is_active !== undefined && filters.is_active !== 'all') params.append('is_active', String(filters.is_active));
      if (typeof filters.skip === 'number') params.append('skip', String(filters.skip));
      if (typeof filters.limit === 'number') params.append('limit', String(filters.limit));
      const endpoint = params.toString() ? `/schedules?${params}` : '/schedules';
      return apiRequest(endpoint);
    },

    create: async (data: {
      subject_id: number;
      faculty_id: number;
      day_of_week: string;
      start_time: string;
      end_time: string;
      semester: number;
      /** Default: the timetable in use. */
      term_id?: number;
      academic_year?: number;
      classroom?: string;
      instructor_name?: string;
      notes?: string;
    }) => {
      return apiRequest('/schedules', {
        method: 'POST',
        body: JSON.stringify(data),
      });
    },

    update: async (id: number, data: Partial<{
      subject_id: number;
      faculty_id: number;
      day_of_week: string;
      start_time: string;
      end_time: string;
      semester: number;
      academic_year: number;
      classroom?: string;
      instructor_name?: string;
      is_active?: boolean;
      notes?: string;
    }>) => {
      return apiRequest(`/schedules/${id}`, {
        method: 'PUT',
        body: JSON.stringify(data),
      });
    },

    delete: async (id: number) => {
      return apiRequest(`/schedules/${id}`, {
        method: 'DELETE',
      });
    },

    /** Copies a term's active slots into another term; clashing slots are skipped. */
    copy: async (data: {
      from_term_id: number;
      to_term_id: number;
      faculty_id?: number;
      semester?: number;
      include_teachers?: boolean;
    }): Promise<TimetableCopyResult> => apiRequest('/schedules/copy', { method: 'POST', body: JSON.stringify(data) }),

    toggle: async (id: number) => {
      return apiRequest(`/schedules/${id}/toggle`, {
        method: 'POST',
      });
    },
  },

  // Dashboard and sidebar statistics
  dashboard: {
    getSidebarStats: async () => apiRequest('/sidebar/stats'),
    getDashboardStats: async () => apiRequest('/dashboard/stats'),
    getSystemHealth: async () => apiRequest('/system/health'),
    getStudentPerformance: async () => apiRequest('/student-performance/'),
    getRealtimeMetrics: async () => apiRequest('/realtime/metrics'),
  },



  // Student Attendance methods (comprehensive)
  studentAttendance: {
    /** §13.12 metrics (legacy fields + `percentage`/`has_data`/`eligible`/`band`/...). */
    getSummary: async (termId?: number): Promise<MetricsBlock & Record<string, any>> => {
      const params = new URLSearchParams();
      appendIfDefined(params, 'term_id', termId);
      return apiRequest(withQuery('/student-attendance/summary', params));
    },

    getRecords: async (filters: {
      startDate?: string;
      endDate?: string;
      subjectId?: number;
      status?: string;
      limit?: number;
      offset?: number;
    } = {}) => {
      const params = new URLSearchParams();
      if (filters.startDate) params.append('start_date', filters.startDate);
      if (filters.endDate) params.append('end_date', filters.endDate);
      if (filters.subjectId) params.append('subject_id', filters.subjectId.toString());
      if (filters.status) params.append('status', filters.status);
      if (filters.limit) params.append('limit', filters.limit.toString());
      if (filters.offset) params.append('offset', filters.offset.toString());

      const endpoint = params.toString() ? `/student-attendance/records?${params}` : '/student-attendance/records';
      return apiRequest(endpoint);
    },

    /** Bare list by default; `envelope: true` → `{subjects, total_subjects, ...metric fields}`. */
    getSubjectBreakdown: async (termId?: number, options: { envelope?: boolean } = {}) => {
      const params = new URLSearchParams();
      appendIfDefined(params, 'term_id', termId);
      if (options.envelope) params.append('envelope', 'true');
      return apiRequest(withQuery('/student-attendance/subject-breakdown', params));
    },

    getAnalytics: async (period: string = 'semester', termId?: number) => {
      const params = new URLSearchParams({ period });
      appendIfDefined(params, 'term_id', termId);
      return apiRequest(withQuery('/student-attendance/analytics', params));
    },

    getGoals: async (termId?: number) => {
      const params = new URLSearchParams();
      appendIfDefined(params, 'term_id', termId);
      return apiRequest(withQuery('/student-attendance/goals', params));
    },
  },

  // Streaks & badges (metrics service backed)
  streaks: {
    getMyStreaks: async (periodDays: number = 180) =>
      apiRequest(`/streaks-badges/my-streaks?period_days=${periodDays}`),
    getMyBadges: async () => apiRequest('/streaks-badges/my-badges'),
  },

  // Academic Metrics methods
  /** The signed-in user's own calendar page settings. */
  calendarSettings: {
    get: (): Promise<CalendarSettings> => apiRequest('/calendar/settings'),
    update: (settings: CalendarSettings): Promise<CalendarSettings> =>
      apiRequest('/calendar/settings', { method: 'PUT', body: JSON.stringify(settings) }),
  },

  academicMetrics: {
    getCurrentSemester: async () => {
      const response = await apiRequest('/academic-metrics/current-semester');
      // Handle wrapped response format: { success: true, data: {...}, semester_info: {...} }
      return response.data || response;
    },

    getSummary: async (startDate: string, endDate: string, semester?: number, academicYear?: number) => {
      const params = new URLSearchParams({
        start_date: startDate,
        end_date: endDate,
      });
      if (semester) params.append('semester', semester.toString());
      if (academicYear) params.append('academic_year', academicYear.toString());
      return apiRequest(`/academic-metrics/summary?${params}`);
    },

    calculate: async (startDate: string, endDate: string, semester?: number, academicYear?: number) => {
      const params = new URLSearchParams({
        start_date: startDate,
        end_date: endDate,
      });
      if (semester) params.append('semester', semester.toString());
      if (academicYear) params.append('academic_year', academicYear.toString());
      const response = await apiRequest(`/academic-metrics/calculate?${params}`);
      // Handle wrapped response format: { success: true, data: {...} }
      return response.data || response;
    },

    getDetailedBreakdown: async (startDate: string, endDate: string, semester?: number, academicYear?: number) => {
      const params = new URLSearchParams({
        start_date: startDate,
        end_date: endDate,
      });
      if (semester) params.append('semester', semester.toString());
      if (academicYear) params.append('academic_year', academicYear.toString());
      const response = await apiRequest(`/academic-metrics/detailed-breakdown?${params}`);
      // Handle wrapped response format: { success: true, data: {...} }
      return response.data || response;
    },

    validateData: async (startDate: string, endDate: string) => {
      const params = new URLSearchParams({
        start_date: startDate,
        end_date: endDate,
      });
      const response = await apiRequest(`/academic-metrics/validate-data?${params}`);
      // Handle wrapped response format: { success: true, validation: {...} }
      return response.validation || response;
    },
  },

  // Semester Configuration methods
  semesterConfiguration: {
    getAll: async () => {
      return apiRequest('/admin/semester-config/');
    },

    create: async (data: {
      semester_number: number;
      academic_year: number;
      semester_name: string;
      start_date: string;
      end_date: string;
      total_weeks?: number;
      exam_week_start?: string;
      exam_week_end?: string;
      is_current?: boolean;
      is_active?: boolean;
    }) => {
      return apiRequest('/admin/semester-config/', {
        method: 'POST',
        body: JSON.stringify(data),
      });
    },

    update: async (id: number, data: {
      semester_number?: number;
      academic_year?: number;
      semester_name?: string;
      start_date?: string;
      end_date?: string;
      total_weeks?: number;
      exam_week_start?: string;
      exam_week_end?: string;
      is_current?: boolean;
      is_active?: boolean;
    }) => {
      return apiRequest(`/admin/semester-config/${id}`, {
        method: 'PUT',
        body: JSON.stringify(data),
      });
    },

    delete: async (id: number) => {
      return apiRequest(`/admin/semester-config/${id}`, {
        method: 'DELETE',
      });
    },

    setCurrent: async (id: number) => {
      return apiRequest(`/admin/semester-config/${id}/set-current`, {
        method: 'POST',
      });
    },
  },

  /**
   * Terms (academic periods) CRUD — contract v1 (admin). `is_current`/`state` are
   * computed from dates by the server. Validation errors → 400 `{detail}`,
   * overlaps → 409; use `parseApiError(err).message` to display them.
   */
  semesterConfig: {
    list: async (): Promise<SemesterConfig[]> => {
      const res = await apiRequest('/admin/semester-config/');
      if (Array.isArray(res)) return res as SemesterConfig[];
      const items = res?.items ?? res?.terms ?? res?.data;
      return Array.isArray(items) ? (items as SemesterConfig[]) : [];
    },

    /** Current term, or `{term: null, term_state}` when between terms (server answers 404). */
    getCurrent: async (): Promise<CurrentTermResult> => {
      try {
        const res = await apiRequest('/admin/semester-config/current');
        if (!res) return { term: null, term_state: 'between_terms' };
        const term = (res.term ?? res) as SemesterConfig;
        return { term: term?.id ? term : null, term_state: (res.term_state as TermState) || (term?.id ? 'active' : 'between_terms') };
      } catch (err) {
        const info = parseApiError(err);
        if (info.status === 404) {
          const state = getErrorDetailField<TermState>(info, 'term_state') ?? 'between_terms';
          return { term: null, term_state: state };
        }
        throw err;
      }
    },

    /** What is still missing for the current and next term; empty when nothing is. */
    readiness: async (): Promise<TermReadinessItem[]> =>
      (await apiRequest('/admin/semester-config/readiness'))?.items ?? [],

    get: async (id: number): Promise<SemesterConfig> => apiRequest(`/admin/semester-config/${id}`),

    create: async (data: SemesterConfigInput): Promise<SemesterConfig> =>
      apiRequest('/admin/semester-config/', { method: 'POST', body: JSON.stringify(compact({ ...data })) }),

    update: async (id: number, data: SemesterConfigUpdate): Promise<SemesterConfig> =>
      apiRequest(`/admin/semester-config/${id}`, { method: 'PUT', body: JSON.stringify(compact({ ...data })) }),

    /** Soft-deactivates the term (`DELETE`); terms are never hard-deleted. */
    deactivate: async (id: number): Promise<void> => {
      await apiRequest(`/admin/semester-config/${id}`, { method: 'DELETE' });
    },
  },

  /** Whether notifications can also be emailed, and the state of the outgoing queue (admins). */
  email: {
    status: async (): Promise<EmailStatus> => apiRequest('/notifications/email-status'),
  },

  /** Administrators (needs `manage_admins`). Unknown permission names → 422. */
  admins: {
    list: async (): Promise<AdminAccount[]> => apiRequest('/admins/?limit=1000'),
    create: async (data: {
      name: string;
      department?: string;
      permissions: string[];
      user: { email: string; full_name: string };
    }): Promise<AdminAccount & AccountSetup> => apiRequest('/admins/', { method: 'POST', body: JSON.stringify(data) }),
    /** Only the fields that are sent change. */
    update: async (
      id: number,
      data: { name?: string; department?: string; permissions?: string[]; is_active?: boolean }
    ): Promise<AdminAccount> => apiRequest(`/admins/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  },

  /** Change log (needs `view_audit_log`), newest first. */
  auditLog: {
    list: async (
      filters: { entity_type?: string; action?: string; q?: string; from?: string; to?: string; before_id?: number } = {}
    ): Promise<AuditPage> => {
      const params = new URLSearchParams();
      Object.entries(filters).forEach(([key, value]) => appendIfDefined(params, key, value));
      return apiRequest(withQuery('/audit-log', params));
    },
  },

  /** Attendance policy (any authenticated user). Cached in memory for 5 minutes. */
  attendancePolicy: {
    get: async (options: { force?: boolean } = {}): Promise<AttendancePolicy> => {
      if (!options.force && policyCache && Date.now() - policyCache.at < POLICY_TTL_MS) {
        return policyCache.value;
      }
      if (!options.force && policyInflight) return policyInflight;
      policyInflight = (async () => {
        try {
          const raw = await apiRequest('/system-settings/attendance-policy');
          const value = normalizePolicy((raw ?? {}) as Record<string, unknown>);
          policyCache = { value, at: Date.now() };
          return value;
        } finally {
          policyInflight = null;
        }
      })();
      return policyInflight;
    },

    /** Drops the cached policy (call after an admin edits settings/thresholds/terms). */
    invalidate: (): void => {
      policyCache = null;
    },
  },

  /** Class sessions — contract v1 (`/attendance/sessions*`). */
  sessions: {
    /** Current rotating check-in code for a session (teacher of the session / admin). */
    getPresenceCode: async (sessionId: number): Promise<PresenceCodeInfo> => {
      return apiRequest(`/attendance/sessions/${sessionId}/presence-code`);
    },

    /** How many of the class are here so far (teacher of the session / admin). */
    getCheckinCount: async (sessionId: number): Promise<CheckinCountInfo> => {
      return apiRequest(`/attendance/sessions/${sessionId}/checkin-count`);
    },

    /** Face check-in attempts for a session, newest first (teacher of the session / admin). */
    getFaceAttempts: async (sessionId: number): Promise<FaceAttemptsResponse> => {
      const res = await apiRequest(`/attendance/sessions/${sessionId}/face-attempts`);
      return {
        session_id: res?.session_id ?? sessionId,
        attempts: Array.isArray(res?.attempts) ? (res.attempts as FaceAttempt[]) : [],
        summary: res?.summary ?? { total: 0, successes: 0, failures: 0, by_outcome: {} },
      };
    },

    /** Past sessions nobody recorded + sessions flagged for review (admin: all; teacher: own). */
    listUnrecorded: async (
      range: { from?: string; to?: string; limit?: number; offset?: number } = {}
    ): Promise<UnrecordedSessionsResponse> => {
      const params = new URLSearchParams();
      appendIfDefined(params, 'from', range.from);
      appendIfDefined(params, 'to', range.to);
      appendIfDefined(params, 'limit', range.limit);
      appendIfDefined(params, 'offset', range.offset);
      const res = await apiRequest(withQuery('/attendance/sessions/unrecorded', params));
      const sessions = Array.isArray(res?.sessions) ? (res.sessions as UnrecordedSession[]) : Array.isArray(res) ? (res as UnrecordedSession[]) : [];
      return {
        sessions,
        schedules_without_teacher: toNum(res?.schedules_without_teacher, 0),
        total: toNum(res?.total, sessions.length),
        limit: toNum(res?.limit, sessions.length),
        offset: toNum(res?.offset, 0),
        has_more: Boolean(res?.has_more),
      };
    },

    /** Sessions for a date (materialized on demand) with status + counts. */
    list: async (filters: SessionListFilters = {}): Promise<ClassSessionInfo[]> => {
      const params = new URLSearchParams();
      appendIfDefined(params, 'date', filters.date);
      appendIfDefined(params, 'faculty_id', filters.faculty_id);
      appendIfDefined(params, 'semester', filters.semester);
      appendIfDefined(params, 'subject_id', filters.subject_id);
      const res = await apiRequest(withQuery('/attendance/sessions', params));
      if (Array.isArray(res)) return res as ClassSessionInfo[];
      return Array.isArray(res?.sessions) ? (res.sessions as ClassSessionInfo[]) : [];
    },

    /** Register for one session; unmarked students have `status: null`. */
    getRegister: async (sessionId: number): Promise<SessionRegister> =>
      apiRequest(`/attendance/sessions/${sessionId}/register`),

    /**
     * Register submission (send only changed rows). Errors: 400 `invalid_entries`
     * (per-row `errors`), 409 `confirm_held` / `session_cancelled`.
     */
    submitRegister: async (sessionId: number, body: RegisterSubmission): Promise<RegisterResult> =>
      apiRequest(`/attendance/sessions/${sessionId}/register`, {
        method: 'POST',
        body: JSON.stringify(compact({ ...body })),
      }),

    cancel: async (sessionId: number, reason: string): Promise<ClassSessionInfo & Record<string, unknown>> =>
      apiRequest(`/attendance/sessions/${sessionId}/cancel`, { method: 'POST', body: JSON.stringify({ reason }) }),

    uncancel: async (sessionId: number, reason: string): Promise<ClassSessionInfo & Record<string, unknown>> =>
      apiRequest(`/attendance/sessions/${sessionId}/uncancel`, { method: 'POST', body: JSON.stringify({ reason }) }),

    /** Admin: keep a session flagged `review_required` by a calendar change (reason required, audited). */
    clearReview: async (sessionId: number, reason: string): Promise<{ success: boolean; session: ClassSessionInfo }> =>
      apiRequest(`/attendance/sessions/${sessionId}/clear-review`, { method: 'POST', body: JSON.stringify({ reason }) }),

    createMakeup: async (input: MakeupSessionInput): Promise<ClassSessionInfo & Record<string, unknown>> =>
      apiRequest('/attendance/sessions/makeup', { method: 'POST', body: JSON.stringify(compact({ ...input })) }),
  },

  /** Individual attendance records (admin tooling). */
  records: {
    /** Include/exclude a record from metrics (admin; reason required, audited). */
    setMetricsExclusion: async (recordId: number, excluded: boolean, reason: string) =>
      apiRequest(`/attendance/records/${recordId}/metrics-exclusion`, {
        method: 'PATCH',
        body: JSON.stringify({ excluded, reason }),
      }),

    getAudit: async (recordId: number): Promise<AttendanceAuditEntry[]> => {
      const res = await apiRequest(`/attendance/records/${recordId}/audit`);
      if (Array.isArray(res)) return res as AttendanceAuditEntry[];
      return Array.isArray(res?.entries) ? (res.entries as AttendanceAuditEntry[]) : [];
    },
  },

  /** Automatic absence finalization (admin). */
  autoAbsent: {
    /** Runs the finalizer now; optional `date` (YYYY-MM-DD, within the active term, ≤30 days back). */
    trigger: async (date?: string): Promise<AutoAbsentTriggerResult> =>
      apiRequest('/auto-absent/trigger', {
        method: 'POST',
        body: JSON.stringify(date ? { date } : {}),
      }),

    status: async (): Promise<AutoAbsentStatus> => apiRequest('/auto-absent/status'),

    runs: async (limit: number = 20): Promise<JobRun[]> => {
      const res = await apiRequest(`/auto-absent/runs?limit=${limit}`);
      if (Array.isArray(res)) return res as JobRun[];
      const runs = res?.runs ?? res?.items ?? res?.job_runs;
      return Array.isArray(runs) ? (runs as JobRun[]) : [];
    },
  },

  // Analytics methods
  analytics: {
    getStudentInsights: async (studentId: number) => {
      return apiRequest(`/analytics/student-insights/${studentId}`);
    },

    getAttendanceTrends: async (studentId?: number, days: number = 30) => {
      const params = new URLSearchParams();
      if (studentId) params.append('student_id', studentId.toString());
      if (days !== 30) params.append('days', days.toString());
      const endpoint = params.toString() ? `/analytics/attendance-trends?${params}` : '/analytics/attendance-trends';
      return apiRequest(endpoint);
    },

    getClassAverages: async (classId?: number) => {
      const params = new URLSearchParams();
      if (classId) params.append('class_id', classId.toString());
      const endpoint = params.toString() ? `/analytics/class-averages?${params}` : '/analytics/class-averages';
      return apiRequest(endpoint);
    },
  },

  // System Settings methods
  systemSettings: {
    getAttendanceThresholds: async (activeOnly: boolean = true) => {
      const params = activeOnly ? '?active_only=true' : '';
      return apiRequest(`/system-settings/attendance-thresholds${params}`);
    },

    getAttendanceThreshold: async (id: number) => {
      return apiRequest(`/system-settings/attendance-thresholds/${id}`);
    },

    updateAttendanceThreshold: async (id: number, data: any) => {
      return apiRequest(`/system-settings/attendance-thresholds/${id}`, {
        method: 'PUT',
        body: JSON.stringify(data),
      });
    },

    createAttendanceThreshold: async (data: any) => {
      return apiRequest(`/system-settings/attendance-thresholds`, {
        method: 'POST',
        body: JSON.stringify(data),
      });
    },

    deleteAttendanceThreshold: async (id: number) => {
      return apiRequest(`/system-settings/attendance-thresholds/${id}`, {
        method: 'DELETE',
      });
    },

    resetAttendanceThresholds: async () => {
      return apiRequest(`/system-settings/attendance-thresholds/reset`, {
        method: 'POST',
      });
    },

    getSettings: async (category?: string) => {
      const params = category ? `?category=${category}` : '';
      return apiRequest(`/system-settings/settings${params}`);
    },

    getSetting: async (key: string) => {
      return apiRequest(`/system-settings/settings/${key}`);
    },

    /** Admin: the full face verification policy (`face_verification` setting). */
    getMyNetwork: async (): Promise<MyNetwork> => apiRequest('/system-settings/my-network'),

    getFacePolicy: async (): Promise<Partial<FacePolicySettings>> => {
      try {
        const res = await apiRequest('/system-settings/settings/face_verification');
        return (res?.value ?? {}) as Partial<FacePolicySettings>;
      } catch (err) {
        if (parseApiError(err).status === 404) return {};
        throw err;
      }
    },

    /** Admin: partial update, merged server-side; 400 with a message for invalid values. */
    updateFacePolicy: async (value: Partial<FacePolicySettings>): Promise<Partial<FacePolicySettings>> => {
      const res = await apiRequest('/system-settings/settings/face_verification', {
        method: 'PUT',
        body: JSON.stringify({ value }),
      });
      return (res?.value ?? {}) as Partial<FacePolicySettings>;
    },
  },

  // Teacher Dashboard methods
  teacher: {
    getDashboard: async () => {
      return apiRequest('/teacher/dashboard');
    },

    getSchedule: async (dayOfWeek?: string) => {
      const params = dayOfWeek ? `?day_of_week=${dayOfWeek}` : '';
      return apiRequest(`/teacher/schedule${params}`);
    },

    getSubjectStudents: async (subjectId: number, semester: number, facultyId?: number) => {
      const params = new URLSearchParams();
      params.append('semester', semester.toString());
      if (facultyId) params.append('faculty_id', facultyId.toString());
      return apiRequest(`/teacher/subjects/${subjectId}/students?${params}`);
    },

    /**
     * Register view for a subject/date. Unmarked students have `attendance_status: null`.
     * Includes `session` (+ `sessions` when the subject has several slots that day —
     * pass `sessionId` to pick one).
     */
    getSubjectStudentsWithAttendance: async (
      subjectId: number,
      semester: number,
      date?: string,
      sessionId?: number | null
    ): Promise<TeacherRosterResponse> => {
      const params = new URLSearchParams();
      params.append('semester', semester.toString());
      if (date) params.append('date', date);
      appendIfDefined(params, 'session_id', sessionId);
      return apiRequest(`/teacher/subjects/${subjectId}/students-with-attendance?${params}`);
    },

    getSubjectAttendance: async (subjectId: number, startDate?: string, endDate?: string) => {
      const params = new URLSearchParams();
      if (startDate) params.append('start_date', startDate);
      if (endDate) params.append('end_date', endDate);
      const query = params.toString() ? `?${params}` : '';
      return apiRequest(`/teacher/subjects/${subjectId}/attendance${query}`);
    },

    getSubjectAnalytics: async (subjectId: number, semester: number, termId?: number) => {
      const params = new URLSearchParams({ semester: String(semester) });
      appendIfDefined(params, 'term_id', termId);
      return apiRequest(`/teacher/subjects/${subjectId}/analytics?${params}`);
    },

    getProfile: async () => {
      return apiRequest('/teachers/me');
    },

    updateProfile: async (data: any) => {
      return apiRequest('/teachers/me', {
        method: 'PUT',
        body: JSON.stringify(data),
      });
    },

    // Attendance marking endpoints
    getMyClasses: async () => {
      return apiRequest('/teacher/attendance/my-classes');
    },

    /** Single-record write; may answer 409 `confirm_held` (resend with `confirm_held: true`). */
    markAttendance: async (data: {
      student_id: number;
      subject_id: number;
      date: string;
      status: string;
      period?: number;
      time_slot?: string;
      notes?: string;
      session_id?: number;
      reason?: string;
      confirm_held?: boolean;
    }) => {
      return apiRequest('/teacher/attendance/mark', {
        method: 'POST',
        body: JSON.stringify(compact({ ...data })),
      });
    },

    /**
     * Register submission (send only changed rows). Errors: 400 `invalid_entries`
     * (per-row `errors`), 409 `confirm_held` (`students_without_record`) or
     * `session_cancelled`. Use `parseApiError` to read them.
     */
    bulkMarkAttendance: async (data: {
      subject_id: number;
      semester: number;
      faculty_id: number;
      date: string;
      period?: number;
      time_slot?: string;
      session_id?: number;
      attendance_records: Array<{ student_id: number; status: string; reason?: string }>;
    } & RegisterSubmitOptions): Promise<RegisterResult> => {
      return apiRequest('/teacher/attendance/bulk-mark', {
        method: 'POST',
        body: JSON.stringify(compact({ ...data })),
      });
    },

    // Calendar endpoints (view-only)
    getCalendar: async (startDate: string, endDate: string) => {
      const params = new URLSearchParams({
        start_date: startDate,
        end_date: endDate,
      });
      return apiRequest(`/teacher/calendar?${params}`);
    },

    // Notification endpoints
    sendNotification: async (data: {
      title: string;
      message: string;
      subject_id: number;
      semester: number;
      priority?: string;
      type?: string;
    }) => {
      return apiRequest('/teacher/notifications/send', {
        method: 'POST',
        body: JSON.stringify(data),
      });
    },

    getNotifications: async (skip: number = 0, limit: number = 50) => {
      const params = new URLSearchParams({
        skip: skip.toString(),
        limit: limit.toString(),
      });
      return apiRequest(`/teacher/notifications?${params}`);
    },

    // Inbox endpoints (per-user)
    getInbox: async (onlyUnread: boolean = true, skip: number = 0, limit: number = 20) => {
      const params = new URLSearchParams({
        only_unread: String(onlyUnread),
        skip: String(skip),
        limit: String(limit),
      });
      return apiRequest(`/teacher/notifications/inbox?${params}`);
    },

    markRead: async (notificationId: number) => {
      return apiRequest(`/teacher/notifications/${notificationId}/read`, {
        method: 'POST',
      });
    },

    clearOne: async (notificationId: number) => {
      return apiRequest(`/teacher/notifications/${notificationId}/clear`, {
        method: 'POST',
      });
    },

    clearAll: async () => {
      return apiRequest(`/teacher/notifications/clear`, {
        method: 'POST',
      });
    },

    // Class cancellation (session-level; pass session_id when known)
    cancelClass: async (data: {
      schedule_id?: number;
      session_id?: number;
      date: string;
      reason?: string;
      notify_students?: boolean;
    }) => {
      return apiRequest('/teacher/classes/cancel', {
        method: 'POST',
        body: JSON.stringify(
          compact({
            schedule_id: data.schedule_id,
            session_id: data.session_id,
            date: data.date,
            reason: data.reason?.trim() || 'Teacher unavailable',
            notify_students: data.notify_students !== false, // Default true
          })
        ),
      });
    },

    /** Restores a cancelled session (`session_id`, or `subject_id` + `date`); reason required. */
    uncancelClass: async (data: {
      session_id?: number;
      schedule_id?: number;
      subject_id?: number;
      date?: string;
      reason: string;
    }) => {
      return apiRequest('/teacher/classes/uncancel', {
        method: 'POST',
        body: JSON.stringify(compact({ ...data })),
      });
    },
  },

  // Teachers Admin methods (for admin panel teacher management)
  teachers: {
    /** One page of the current teachers by name, or with `removed` of the removed ones. `search`: name, teacher ID, email or department. */
    list: async (query: { search?: string; faculty_id?: number; removed?: boolean; skip?: number; limit?: number } = {}): Promise<{ total: number; items: DirectoryTeacher[] }> => {
      const params = new URLSearchParams();
      Object.entries(query).forEach(([key, value]) => appendIfDefined(params, key, value));
      return apiRequest(withQuery('/teachers/list', params));
    },

    /** What importing this CSV text would do; changes nothing. */
    checkImport: async (csv: string): Promise<TeacherImportCheck> =>
      apiRequest('/teachers/import/check', { method: 'POST', body: JSON.stringify({ csv }) }),
    /** `expected`: `ready` from the check. */
    runImport: async (csv: string, expected: number): Promise<TeacherImportResult> =>
      apiRequest('/teachers/import', { method: 'POST', body: JSON.stringify({ csv, expected }) }),

    /** Active teachers whose name or teacher ID contains the text, at most 20. */
    search: async (text: string): Promise<{ id: number; name: string; teacher_id: string }[]> =>
      apiRequest(`/teachers/?${new URLSearchParams({ search: text, limit: '20' })}`),

    getById: async (id: number) => {
      return apiRequest(`/teachers/${id}`);
    },

    create: async (data: {
      user: { email: string; full_name: string };
      teacher_id?: string; // optional: server will auto-generate when omitted
      name: string;
      faculty_id?: number;
      department?: string;
      phone_number?: string;
      office_location?: string;
    }) => {
      // Omit undefined to keep payload clean
      const payload: any = { ...data };
      if (!payload.teacher_id) delete payload.teacher_id;
      return apiRequest('/teachers/', {
        method: 'POST',
        body: JSON.stringify(payload),
      });
    },

    update: async (id: number, data: {
      /** Display name; also updates the login's full name. */
      name?: string;
      faculty_id?: number;
      department?: string;
      phone_number?: string;
      office_location?: string;
    }) => {
      return apiRequest(`/teachers/${id}`, {
        method: 'PUT',
        body: JSON.stringify(data),
      });
    },

    /** Remove a teacher: no sign-in any more, everything kept. `restore` undoes it. */
    delete: async (id: number) => {
      return apiRequest(`/teachers/${id}`, {
        method: 'DELETE',
      });
    },
    restore: async (id: number): Promise<void> => {
      await apiRequest(`/teachers/${id}/restore`, { method: 'POST' });
    },

    // Subject assignment management
    getAssignments: async (teacherId: number) => {
      return apiRequest(`/teachers/${teacherId}/assignments`);
    },

    addAssignment: async (teacherId: number, scheduleId: number) => {
      return apiRequest(`/teachers/${teacherId}/assignments`, {
        method: 'POST',
        body: JSON.stringify({ schedule_id: scheduleId }),
      });
    },

    removeAssignment: async (teacherId: number, scheduleId: number) => {
      return apiRequest(`/teachers/${teacherId}/assignments/${scheduleId}`, {
        method: 'DELETE',
      });
    },

    getUnassignedSchedules: async (facultyId?: number, semester?: number) => {
      const params = new URLSearchParams();
      if (facultyId) params.append('faculty_id', facultyId.toString());
      if (semester) params.append('semester', semester.toString());
      const query = params.toString() ? `?${params}` : '';
      return apiRequest(`/teachers/schedules/unassigned${query}`);
    },

    getCount: async (facultyId?: number): Promise<{ total_teachers: number; removed: number }> => {
      const params = facultyId ? `?faculty_id=${facultyId}` : '';
      return apiRequest(`/teachers/stats/count${params}`);
    },
  },
};

// Helper client for services that need axios-like interface
export const apiClient = {
  get: async <T = any>(path: string): Promise<{ data: T }> => {
    const data = await apiRequest<T>(path);
    return { data };
  },
  post: async <T = any>(path: string, body?: any): Promise<{ data: T }> => {
    const data = await apiRequest<T>(path, {
      method: 'POST',
      body: body ? JSON.stringify(body) : undefined,
    });
    return { data };
  },
  put: async <T = any>(path: string, body?: any): Promise<{ data: T }> => {
    const data = await apiRequest<T>(path, {
      method: 'PUT',
      body: body ? JSON.stringify(body) : undefined,
    });
    return { data };
  },
  delete: async <T = any>(path: string): Promise<{ data: T }> => {
    const data = await apiRequest<T>(path, { method: 'DELETE' });
    return { data };
  },
};

// Local type to satisfy register function without importing from elsewhere
// RegisterData imported from './types'
