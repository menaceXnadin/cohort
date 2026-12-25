import type { PaymentMethod } from '@/integrations/api/client';

export const METHODS: Record<PaymentMethod, string> = {
  cash: 'Cash',
  bank: 'Bank deposit or transfer',
  online: 'Online wallet',
  cheque: 'Cheque',
  other: 'Other',
};

/** "Rs. 1,250.50", as in the messages of the server. */
export const money = (amount: number) =>
  `${amount < 0 ? '−' : ''}Rs. ${Math.abs(amount).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

/** What was typed as an amount, or null when it isn't one with at most 2 decimals. "1,250.50" is fine. */
export const readMoney = (text: string): number | null => {
  const plain = text.replace(/[,\s]/g, '');
  return /^\d{1,9}(\.\d{1,2})?$/.test(plain) && Number(plain) > 0 ? Number(plain) : null;
};

export const feeDay = (iso: string) =>
  new Date(`${iso}T00:00:00`).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });

export const countStudents = (n: number) => (n === 1 ? '1 student' : `${n.toLocaleString()} students`);

/** Unlike `crypto.randomUUID`, this also works on a plain http address. */
export const newRequestId = () => {
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const hex = Array.from(b, (x) => x.toString(16).padStart(2, '0')).join('');
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-');
};
