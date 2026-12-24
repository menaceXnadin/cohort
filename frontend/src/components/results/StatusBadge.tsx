import React from 'react';
import { Badge } from '@/components/ui/badge';
import type { ResultStatus } from '@/integrations/api/client';
import { STATUS_LABELS } from './statusLabels';

const VARIANTS: Record<ResultStatus, React.ComponentProps<typeof Badge>['variant']> = {
  not_started: 'secondary',
  draft: 'info',
  submitted: 'warning',
  published: 'success',
};

export const StatusBadge: React.FC<{ status: ResultStatus }> = ({ status }) => (
  <Badge variant={VARIANTS[status]}>{STATUS_LABELS[status]}</Badge>
);
