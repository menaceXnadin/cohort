import React from 'react';
import { Badge } from '@/components/ui/badge';
import type { Loan } from '@/integrations/api/client';
import { day, lateness } from './format';

/** One borrowed book, open or closed. Buttons go in `children`. */
const LoanRow: React.FC<{ loan: Loan; children?: React.ReactNode }> = ({ loan, children }) => (
  <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3">
    <div className="min-w-0 flex-1 basis-56">
      <div className="flex flex-wrap items-center gap-2 text-body-strong text-text-primary">
        <span className="break-words">{loan.title}</span>
        {loan.outcome === 'lost' && <Badge variant="destructive">Lost</Badge>}
        {!loan.closed_on && loan.days_late > 0 && <Badge variant="destructive">Overdue</Badge>}
      </div>
      <p className="break-words text-caption text-text-muted">{loan.authors} · Copy {loan.number}</p>
      <p className="text-caption text-text-muted">
        {loan.closed_on
          ? `Borrowed ${day(loan.lent_on)}, ${loan.outcome === 'lost' ? 'reported lost' : 'returned'} ${day(loan.closed_on)}`
          : `Due ${day(loan.due_on)}${loan.renewals ? `, renewed ${loan.renewals === 1 ? 'once' : `${loan.renewals} times`}` : ''}`}
        {lateness(loan) && <span className={loan.closed_on ? undefined : 'text-status-error'}> · {lateness(loan)}</span>}
      </p>
    </div>
    {children && <div className="flex gap-1">{children}</div>}
  </li>
);

export default LoanRow;
