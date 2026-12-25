import React from 'react';
import type { LeaveBalance, LeaveType } from '@/integrations/api/client';
import { LEAVE_TYPES } from './format';

const one = ({ leave_type, allowed, used }: LeaveBalance) =>
  `${LEAVE_TYPES[leave_type].toLowerCase()} ${allowed === null ? `${used} days (no limit)` : `${used} of ${allowed} days`}`;

/** "sick leave 3 of 12 days, …": what was taken in a year. */
const BalanceText: React.FC<{ balance: LeaveBalance[]; only?: LeaveType }> = ({ balance, only }) => (
  <>{only ? 'Taken: ' : ''}{balance.filter((b) => !only || b.leave_type === only).map(one).join(', ')}</>
);

export default BalanceText;
