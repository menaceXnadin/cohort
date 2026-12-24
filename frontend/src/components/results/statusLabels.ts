import type { ResultStatus } from '@/integrations/api/client';

export const STATUS_LABELS: Record<ResultStatus, string> = {
  not_started: 'Not started',
  draft: 'In progress',
  submitted: 'Waiting to be published',
  published: 'Published',
};
