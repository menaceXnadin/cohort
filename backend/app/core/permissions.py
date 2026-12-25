"""What an administrator may change (``admins.permissions``).

Every admin can read the whole admin portal; permissions limit writes, plus reading the
administrators and the change log. Enforced by ``require_permission`` in ``app.api.dependencies``.
"""
MANAGE_STUDENTS = "manage_students"
MANAGE_ADMISSIONS = "manage_admissions"
MANAGE_TEACHERS = "manage_teachers"
MANAGE_ACADEMICS = "manage_academics"
MANAGE_ATTENDANCE = "manage_attendance"
MANAGE_LEAVE = "manage_leave"
MANAGE_RESULTS = "manage_results"
MANAGE_EXAMS = "manage_exams"
MANAGE_FEES = "manage_fees"
MANAGE_LIBRARY = "manage_library"
MANAGE_HOSTEL = "manage_hostel"
MANAGE_HR = "manage_hr"
MANAGE_SETTINGS = "manage_settings"
SEND_NOTIFICATIONS = "send_notifications"
VIEW_AUDIT_LOG = "view_audit_log"
MANAGE_ADMINS = "manage_admins"

#: name -> what it allows, worded to follow "You don't have permission to".
PERMISSIONS: dict[str, str] = {
    MANAGE_STUDENTS: "manage students",
    MANAGE_ADMISSIONS: "see or decide on applications",
    MANAGE_TEACHERS: "manage teachers",
    MANAGE_ACADEMICS: "manage faculties, subjects, timetables, terms, the calendar, course materials or assignments",
    MANAGE_ATTENDANCE: "change attendance or class sessions",
    MANAGE_LEAVE: "see or decide on leave requests",
    MANAGE_RESULTS: "publish results or change grading rules",
    MANAGE_EXAMS: "manage exams",
    MANAGE_FEES: "see or manage fees and payments",
    MANAGE_LIBRARY: "manage the library or see who borrows what",
    MANAGE_HOSTEL: "manage hostels or see who lives in them",
    MANAGE_HR: "see or manage staff records and salaries",
    MANAGE_SETTINGS: "change settings",
    SEND_NOTIFICATIONS: "send notifications",
    VIEW_AUDIT_LOG: "see the change log",
    MANAGE_ADMINS: "manage administrators",
}
ALL_PERMISSIONS: tuple[str, ...] = tuple(PERMISSIONS)
