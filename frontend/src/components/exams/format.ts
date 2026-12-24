import type { ExamStanding, ExamStatus } from '@/integrations/api/client';

export const EXAM_STATUS_LABELS: Record<ExamStatus, string> = {
  not_scheduled: 'Not scheduled',
  draft: 'Draft',
  published: 'Published',
};

export const examDay = (iso: string) =>
  new Date(`${iso}T00:00:00`).toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' });

export const examHours = (exam: { start_time: string; end_time: string }) =>
  `${exam.start_time.slice(0, 5)}–${exam.end_time.slice(0, 5)}`;

/** Why a student may or may not sit, in a few words. */
export const standingText = (s: ExamStanding, minimum: number): string => {
  switch (s.basis) {
    case 'decision':
      return s.reason ?? '';
    case 'retake':
      return "Retake: attendance isn't needed";
    case 'no_attendance':
      return 'No attendance recorded yet';
    case 'attendance':
      return s.allowed ? `Attendance ${s.percentage}%` : `Attendance ${s.percentage}%, at least ${minimum}% is needed`;
    default:
      return '';
  }
};
