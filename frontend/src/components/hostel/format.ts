import type { Hostel, HostelRoom } from '@/integrations/api/client';
import { feeDay, money } from '@/components/fees/format';

export { feeDay as day, money };

export const RESIDENTS: Record<Hostel['residents'], string> = { women: 'Women', men: 'Men', everyone: 'Women and men' };

export const count = (n: number, one: string) => `${n.toLocaleString()} ${one}${n === 1 ? '' : 's'}`;

export const freeBeds = (room: HostelRoom) => (room.in_use ? Math.max(room.beds - room.residents.length, 0) : 0);

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

/** Today on this computer; the server checks dates against campus time. */
export const today = () => iso(new Date());

export const monthName = (month: string) => new Date(`${month}T00:00:00`).toLocaleDateString('en-US', { month: 'long', year: 'numeric' });

/** Months that can be charged: the next one, this one and the last 12. */
export const billMonths = () => {
  const now = new Date();
  return Array.from({ length: 14 }, (_, i) => iso(new Date(now.getFullYear(), now.getMonth() + 1 - i, 1)));
};
