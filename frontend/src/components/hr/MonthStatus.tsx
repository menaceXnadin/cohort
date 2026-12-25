import React from 'react';
import { Badge } from '@/components/ui/badge';
import type { SalaryMonth } from '@/integrations/api/client';
import { day } from './format';

const MonthStatus: React.FC<{ month: SalaryMonth }> = ({ month }) =>
  month.status === 'draft' ? <Badge variant="warning">Draft</Badge>
    : month.paid_on ? <Badge variant="success">Paid on {day(month.paid_on)}</Badge>
      : <Badge variant="info">Finished, not paid</Badge>;

export default MonthStatus;
