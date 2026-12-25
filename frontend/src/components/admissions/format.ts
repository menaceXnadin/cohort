import type { ApplicationStatus } from '@/integrations/api/client';

export const APPLICATION_STATUS_LABELS: Record<ApplicationStatus, string> = {
  submitted: 'New',
  waitlisted: 'Waiting list',
  accepted: 'Accepted',
  enrolled: 'Enrolled',
  rejected: 'Rejected',
  withdrawn: 'Withdrawn',
};

export const APPLICATION_STATUS_VARIANTS = {
  submitted: 'info', waitlisted: 'warning', accepted: 'success', enrolled: 'brand', rejected: 'destructive', withdrawn: 'secondary',
} as const;

/** A date (`2027-05-01`) or a moment, as "May 1, 2027". */
export const longDate = (iso: string) =>
  new Date(iso.length === 10 ? `${iso}T00:00:00` : iso).toLocaleDateString('en-US', { year: 'numeric', month: 'long', day: 'numeric' });

export const isEmail = (text: string) => /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(text.trim());
export const isPhone = (text: string) => /^[0-9+() -]{5,20}$/.test(text.trim());
