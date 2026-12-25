import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft16Regular } from '@fluentui/react-icons';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { ErrorState } from '@/components/feedback/ErrorState';
import { useToast } from '@/hooks/use-toast';
import { api, type FeeCharge, type FeePayment } from '@/integrations/api/client';
import { AccountFigures, Charges, Payments } from './AccountTables';
import AdjustDialog from './AdjustDialog';
import PaymentDialog from './PaymentDialog';
import ReasonDialog from './ReasonDialog';
import { money } from './format';

type Open = { kind: 'pay' | 'charge' | 'discount' } | { kind: 'cancel-charge'; charge: FeeCharge } | { kind: 'cancel-payment'; payment: FeePayment };

/** One student's fees, for the office. */
const AccountView: React.FC<{ studentId: number; onBack: () => void }> = ({ studentId, onBack }) => {
  const { toast } = useToast();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState<Open | null>(null);
  const query = useQuery({ queryKey: ['fees', 'account', studentId], queryFn: () => api.fees.getAccount(studentId) });
  const close = () => setOpen(null);
  const done = (title: string) => {
    toast({ title });
    close();
    void queryClient.invalidateQueries({ queryKey: ['fees'] });
  };
  const a = query.data;
  return (
    <div className="space-y-4">
      <Button variant="ghost" size="sm" onClick={onBack}>
        <ArrowLeft16Regular aria-hidden /> All students
      </Button>
      {query.isError ? (
        <ErrorState title="Couldn't load the account" message={query.error.message} onRetry={() => void query.refetch()} />
      ) : !a ? (
        <Skeleton className="h-64 w-full" />
      ) : (
        <>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h1 className="text-page-title text-text-primary">{a.student.name}</h1>
              <p className="text-body text-text-muted">
                {a.student.student_number} · {a.student.faculty_name ?? '—'}, semester {a.student.semester}
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button variant="outline" onClick={() => setOpen({ kind: 'charge' })}>Add a charge</Button>
              <Button variant="outline" onClick={() => setOpen({ kind: 'discount' })}>Give a discount</Button>
              <Button onClick={() => setOpen({ kind: 'pay' })}>Record a payment</Button>
            </div>
          </div>
          <AccountFigures account={a} />
          <div className="grid items-start gap-4 lg:grid-cols-2">
            <Charges charges={a.charges} onCancel={(charge) => setOpen({ kind: 'cancel-charge', charge })} />
            <Payments payments={a.payments} receipts="/app/fees/receipts" onCancel={(payment) => setOpen({ kind: 'cancel-payment', payment })} />
          </div>
          {open?.kind === 'pay' && (
            <PaymentDialog
              account={a}
              onClose={close}
              onSaved={(p) => {
                done(`Payment recorded, receipt ${p.receipt_no}`);
                navigate(`/app/fees/receipts/${p.id}`);
              }}
            />
          )}
          {(open?.kind === 'charge' || open?.kind === 'discount') && (
            <AdjustDialog account={a} kind={open.kind} onClose={close} onSaved={() => done(open.kind === 'charge' ? 'Charge added' : 'Discount given')} />
          )}
          {open?.kind === 'cancel-charge' && (
            <ReasonDialog
              title={`Cancel "${open.charge.description}"?`}
              description={`${money(Math.abs(open.charge.amount))} will be ${open.charge.amount > 0 ? 'taken off' : 'added back to'} what ${a.student.name} owes.`}
              action={open.charge.amount > 0 ? 'Cancel the charge' : 'Cancel the discount'}
              run={(reason) => api.fees.cancelCharge(open.charge.id, reason)}
              onClose={close}
              onDone={() => done('Cancelled')}
            />
          )}
          {open?.kind === 'cancel-payment' && (
            <ReasonDialog
              title={`Cancel receipt ${open.payment.receipt_no}?`}
              description={`Only for a mistake: ${a.student.name} will owe ${money(open.payment.amount)} again. The receipt stays on record as cancelled.`}
              action="Cancel the payment"
              run={(reason) => api.fees.cancelPayment(open.payment.id, reason)}
              onClose={close}
              onDone={() => done('Payment cancelled')}
            />
          )}
        </>
      )}
    </div>
  );
};

export default AccountView;
