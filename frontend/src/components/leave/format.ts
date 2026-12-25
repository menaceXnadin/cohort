import type { LeaveStatus, LeaveType, PersonLeave } from '@/integrations/api/client';

export const LEAVE_TYPES: Record<LeaveType, string> = {
  sick: 'Sick leave',
  family: 'Family',
  official: 'University or official work',
  other: 'Other',
};

export const ROLES: Record<PersonLeave['role'], string> = { student: 'Student', teacher: 'Teacher', staff: 'Staff' };

export const LEAVE_STATUS_LABELS: Record<LeaveStatus, string> = {
  pending: 'Waiting',
  approved: 'Approved',
  rejected: 'Rejected',
  cancelled: 'Cancelled',
};

export const LEAVE_STATUS_VARIANTS = { pending: 'info', approved: 'success', rejected: 'destructive', cancelled: 'secondary' } as const;

const day = (iso: string) =>
  new Date(`${iso}T00:00:00`).toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' });

export const leaveDates = (leave: { start_date: string; end_date: string }) =>
  leave.start_date === leave.end_date ? day(leave.start_date) : `${day(leave.start_date)} – ${day(leave.end_date)}`;

export const leaveDays = (days: number) => (days === 1 ? '1 day' : `${days} days`);
