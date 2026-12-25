import React from 'react';
import { Link } from 'react-router-dom';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { cn } from '@/lib/utils';
import type { FeeAccount, FeeCharge, FeePayment } from '@/integrations/api/client';
import { METHODS, feeDay, money } from './format';

const Figure: React.FC<{ label: string; value: string; note?: string; alert?: boolean }> = ({ label, value, note, alert }) => (
  <Card className="p-4">
    <dt className="text-caption text-text-muted">{label}</dt>
    <dd className={cn('text-section-title tabular-nums', alert ? 'text-status-error' : 'text-text-primary')}>{value}</dd>
    {note && <dd className="text-caption text-text-muted">{note}</dd>}
  </Card>
);

/** What is owed now, what is late and what comes next. */
export const AccountFigures: React.FC<{ account: FeeAccount }> = ({ account: a }) => (
  <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
    {a.balance < 0 ? (
      <Figure label="Credit" value={money(-a.balance)} note="Used for the next fees" />
    ) : (
      <Figure label="To pay" value={money(a.balance)} note={a.balance === 0 ? 'Everything is paid' : undefined} />
    )}
    <Figure label="Overdue" value={money(a.overdue)} alert={a.overdue > 0} note={a.overdue > 0 ? 'The due date has passed' : undefined} />
    <Figure label="Next due" value={a.next_due ? money(a.next_due.amount) : '—'} note={a.next_due ? `By ${feeDay(a.next_due.due_on)}` : 'Nothing coming up'} />
    <Figure
      label="Paid so far" value={money(a.paid)}
      note={`Of ${money(a.charged - a.discounts)} in fees${a.discounts > 0 ? ` (${money(a.discounts)} discount)` : ''}`}
    />
  </dl>
);

const Section: React.FC<{ title: string; empty: string; children: React.ReactNode[] }> = ({ title, empty, children }) => (
  <Card className="overflow-hidden">
    <h2 className="border-b border-border-subtle px-5 py-3 text-subheading text-text-primary">{title}</h2>
    {children.length === 0 ? (
      <p className="px-5 py-4 text-body text-text-muted">{empty}</p>
    ) : (
      <ul className="divide-y divide-border-subtle">{children}</ul>
    )}
  </Card>
);

const Row: React.FC<{ title: React.ReactNode; notes: (string | false | null | undefined)[]; amount: string; off?: boolean; children?: React.ReactNode }> = ({
  title, notes, amount, off, children,
}) => (
  <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3">
    <div className="min-w-0 flex-1 basis-56">
      <div className="flex flex-wrap items-center gap-2 text-body-strong text-text-primary">{title}</div>
      {notes.map((note) => note && <p key={note} className="break-words text-caption text-text-muted">{note}</p>)}
    </div>
    <p className={cn('whitespace-nowrap text-body-strong tabular-nums', off ? 'text-text-muted line-through' : 'text-text-primary')}>{amount}</p>
    {children && <div className="flex gap-1">{children}</div>}
  </li>
);

const cancelledNote = (row: { cancel_reason?: string | null; cancelled_by?: string | null }) =>
  `Cancelled${row.cancelled_by ? ` by ${row.cancelled_by}` : ''}: ${row.cancel_reason}`;

export const Charges: React.FC<{ charges: FeeCharge[]; onCancel?: (charge: FeeCharge) => void }> = ({ charges, onCancel }) => (
  <Section title="Fees and discounts" empty="No fees yet.">
    {charges.map((c) => (
      <Row
        key={c.id}
        off={c.cancelled}
        amount={money(c.amount)}
        title={
          <>
            <span className="min-w-0 break-words">{c.description}</span>
            {c.cancelled ? <Badge variant="secondary">Cancelled</Badge>
              : c.amount < 0 ? <Badge variant="success">Discount</Badge>
                : c.is_overdue ? <Badge variant="destructive">Overdue</Badge>
                  : c.open === 0 ? <Badge variant="success">Paid</Badge>
                    : c.open < c.amount ? <Badge variant="info">Partly paid</Badge> : null}
          </>
        }
        notes={[
          c.due_on && `Due ${feeDay(c.due_on)}${!c.cancelled && c.open > 0 && c.open < c.amount ? `, ${money(c.open)} still to pay` : ''}`,
          c.added_by !== undefined && `Added ${feeDay(c.added_on)}${c.added_by ? ` by ${c.added_by}` : ''}`,
          c.cancelled && cancelledNote(c),
        ]}
      >
        {onCancel && c.can_cancel && (
          <Button variant="ghost" size="sm" aria-label={`Cancel ${c.description}`} onClick={() => onCancel(c)}>Cancel</Button>
        )}
      </Row>
    ))}
  </Section>
);

interface PaymentsProps {
  payments: FeePayment[];
  /** Address of the receipts, without the id. */
  receipts: string;
  onCancel?: (payment: FeePayment) => void;
}

export const Payments: React.FC<PaymentsProps> = ({ payments, receipts, onCancel }) => (
  <Section title="Payments" empty="No payments yet.">
    {payments.map((p) => (
      <Row
        key={p.id}
        off={p.cancelled}
        amount={money(p.amount)}
        title={<>Receipt {p.receipt_no} {p.cancelled && <Badge variant="secondary">Cancelled</Badge>}</>}
        notes={[
          `${feeDay(p.paid_on)}, ${METHODS[p.method]}${p.reference ? ` (${p.reference})` : ''}`,
          p.received_by && `Recorded by ${p.received_by}`,
          p.cancelled && cancelledNote(p),
        ]}
      >
        <Button variant="outline" size="sm" asChild>
          <Link to={`${receipts}/${p.id}`} aria-label={`Open receipt ${p.receipt_no}`}>Receipt</Link>
        </Button>
        {onCancel && !p.cancelled && (
          <Button variant="ghost" size="sm" aria-label={`Cancel receipt ${p.receipt_no}`} onClick={() => onCancel(p)}>Cancel</Button>
        )}
      </Row>
    ))}
  </Section>
);
