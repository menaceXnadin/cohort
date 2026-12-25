import type { ContractKind, StaffState } from '@/integrations/api/client';
import { feeDay } from '@/components/fees/format';

export { feeDay as day, money, readMoney } from '@/components/fees/format';
export { billMonths, count, monthName, today } from '@/components/hostel/format';

export const KINDS: Record<ContractKind, string> = { permanent: 'Permanent', fixed_term: 'Fixed term', part_time: 'Part time' };

export const STATES: Record<StaffState, string> = { working: 'Working', starting: 'Starting', left: 'Left', no_contract: 'No contract' };

export const STATE_VARIANTS = { working: 'success', starting: 'info', left: 'secondary', no_contract: 'warning' } as const;

export const period = (from: string, to: string | null) => (to ? `${feeDay(from)} to ${feeDay(to)}` : `Since ${feeDay(from)}`);
