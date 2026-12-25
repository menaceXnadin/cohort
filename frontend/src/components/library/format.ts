import type { Borrower, Loan } from '@/integrations/api/client';
import { feeDay, money } from '@/components/fees/format';

export { feeDay as day, money };

export const countBooks = (n: number) => (n === 1 ? '1 book' : `${n.toLocaleString()} books`);
export const countDays = (n: number) => (n === 1 ? '1 day' : `${n} days`);

export const about = (p: Borrower) =>
  [p.is_student ? null : 'Teacher', p.faculty_name, p.semester ? `semester ${p.semester}` : null].filter(Boolean).join(', ') || 'Student';

/** How late a book is or was and what that costs; of a lost one, what it cost. */
export const lateness = (loan: Loan) => {
  if (loan.outcome === 'lost') return loan.fine > 0 ? `${money(loan.fine)} charged` : '';
  if (!loan.days_late) return '';
  const fine = loan.fine > 0 ? `, ${money(loan.fine)}${loan.closed_on ? '' : ' so far'}` : '';
  return `${countDays(loan.days_late)} late${fine}`;
};

/** So the librarian can write the numbers on the books. */
export const addedCopies = (numbers: string[]) =>
  numbers.length === 0 ? undefined
    : numbers.length === 1 ? `Copy number ${numbers[0]}.`
      : `Copy numbers ${numbers[0]} to ${numbers[numbers.length - 1]}.`;

export interface CopiesValue {
  how: 'count' | 'numbers';
  count: number | null;
  text: string;
}

export const MOST = 100;

/** The request for these copies, or null when it isn't complete. */
export const readCopies = ({ how, count, text }: CopiesValue): { count: number } | { numbers: string[] } | null => {
  if (how === 'count') return count !== null && Number.isInteger(count) && count >= 1 && count <= MOST ? { count } : null;
  const numbers = text.split(/[\s,;]+/).filter(Boolean);
  return numbers.length >= 1 && numbers.length <= MOST && numbers.every((n) => /^[\w./-]{1,32}$/.test(n)) ? { numbers } : null;
};
