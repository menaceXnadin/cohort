import type { User } from '@/integrations/api/types';

/** What an admin may change. Same names and order as `backend/app/core/permissions.py`, which enforces them. */
export const PERMISSIONS = [
  { name: 'manage_students', label: 'Students', description: 'Add, edit and deactivate students, reset their face registration and password' },
  { name: 'manage_admissions', label: 'Admissions', description: 'Open rounds for applications, see and decide on applications and enrol the accepted' },
  { name: 'manage_teachers', label: 'Teachers', description: 'Add, edit and deactivate teachers, assign their classes and reset their password' },
  { name: 'manage_academics', label: 'Academics', description: 'Faculties, subjects, timetables, terms, the academic calendar, course materials and assignments' },
  { name: 'manage_attendance', label: 'Attendance', description: 'Take registers, correct attendance, cancel classes and run automatic absences' },
  { name: 'manage_leave', label: 'Leave', description: 'See and decide on leave requests; approved student leave excuses absences' },
  { name: 'manage_results', label: 'Results', description: 'Enter and publish marks, send them back and change the grading rules' },
  { name: 'manage_exams', label: 'Exams', description: 'Schedule and publish exams, choose rooms and decide who may sit' },
  { name: 'manage_fees', label: 'Fees', description: 'See and set fees, charge classes, record payments and give discounts' },
  { name: 'manage_library', label: 'Library', description: 'Keep the catalogue, lend and take back books, see who has them and set the rules' },
  { name: 'manage_hostel', label: 'Hostel', description: 'Keep hostels and rooms, see who lives there, give and end places and charge monthly fees' },
  { name: 'manage_hr', label: 'Staff and salaries', description: 'See and change staff records, contracts and salaries, and record leave of staff' },
  { name: 'manage_settings', label: 'Settings', description: 'Attendance policy, attendance bands and face verification' },
  { name: 'send_notifications', label: 'Notifications', description: 'Send notifications to students and teachers' },
  { name: 'view_audit_log', label: 'Change log', description: 'See who changed what' },
  { name: 'manage_admins', label: 'Administrators', description: 'Add administrators and decide what they may change' },
] as const;

export type Permission = (typeof PERMISSIONS)[number]['name'];

export const hasPermission = (user: Pick<User, 'permissions'> | null | undefined, ...anyOf: Permission[]): boolean =>
  anyOf.some((permission) => user?.permissions?.includes(permission) ?? false);

interface PageRule {
  path: string;
  /** One of these is needed… */
  anyOf: Permission[];
  /** …to open the page at all (`true`), or only to change things on it. */
  toView?: boolean;
}

/** Admin pages by path prefix. Pages that change nothing (dashboard, analytics, monitor) aren't listed. */
const PAGE_RULES: PageRule[] = [
  { path: '/app/students', anyOf: ['manage_students'] },
  { path: '/app/promotion', anyOf: ['manage_students'] },
  { path: '/app/admissions', anyOf: ['manage_admissions'], toView: true },
  { path: '/app/teachers', anyOf: ['manage_teachers'] },
  { path: '/app/faculties', anyOf: ['manage_academics'] },
  { path: '/app/schedules', anyOf: ['manage_academics'] },
  { path: '/app/calendar', anyOf: ['manage_academics'] },
  { path: '/app/admin/semester-configuration', anyOf: ['manage_academics'] },
  { path: '/app/leave', anyOf: ['manage_leave'], toView: true },
  { path: '/app/fees', anyOf: ['manage_fees'], toView: true },
  { path: '/app/library', anyOf: ['manage_library'], toView: true },
  { path: '/app/hostel', anyOf: ['manage_hostel'], toView: true },
  { path: '/app/staff', anyOf: ['manage_hr'], toView: true },
  { path: '/app/exams', anyOf: ['manage_exams'] },
  { path: '/app/materials', anyOf: ['manage_academics'] },
  { path: '/app/assignments', anyOf: ['manage_academics'] },
  { path: '/app/results', anyOf: ['manage_results'] },
  { path: '/app/attendance', anyOf: ['manage_attendance'] },
  { path: '/app/auto-absent', anyOf: ['manage_attendance'] },
  { path: '/app/settings', anyOf: ['manage_settings'] },
  { path: '/app/notifications', anyOf: ['send_notifications'], toView: true },
  { path: '/app/tools/reset-link', anyOf: ['manage_students', 'manage_teachers', 'manage_admins'], toView: true },
  { path: '/app/change-log', anyOf: ['view_audit_log'], toView: true },
  { path: '/app/admins', anyOf: ['manage_admins'], toView: true },
];

/** What this admin can do on an admin page. The server has the final say. */
export const pageAccess = (user: Pick<User, 'permissions'> | null | undefined, pathname: string): 'full' | 'read' | 'none' => {
  const rule = PAGE_RULES.find(({ path }) => pathname === path || pathname.startsWith(`${path}/`));
  if (!rule || hasPermission(user, ...rule.anyOf)) return 'full';
  return rule.toView ? 'none' : 'read';
};
