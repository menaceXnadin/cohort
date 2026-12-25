import React from 'react';
import { useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { PrintFacts, PrintPage, PrintSheet } from '@/components/PrintPage';
import { METHODS, feeDay, money } from '@/components/fees/format';
import { api } from '@/integrations/api/client';

/** A payment receipt to print; `own` for the signed-in student's, and with `:studentId` for their guardian. */
const FeeReceiptPage: React.FC<{ own?: boolean }> = ({ own = false }) => {
  const params = useParams();
  const paymentId = Number(params.paymentId);
  const child = params.studentId ? Number(params.studentId) : null;
  const query = useQuery({
    queryKey: ['fees', 'receipt', child ?? own, paymentId],
    queryFn: () => (child ? api.guardian.getReceipt(child, paymentId) : api.fees.getReceipt(paymentId, own)),
  });
  const p = query.data;
  const back = child ? `/guardian/fees?student=${child}` : own ? '/student/fees' : p ? `/app/fees?student=${p.student.id}` : '/app/fees';
  return (
    <PrintPage back={back} query={query}>
      {p && (
        <PrintSheet>
          <header className="flex items-start justify-between gap-4 border-b border-border-default pb-4">
            <div>
              <h1 className="text-page-title">Payment receipt</h1>
              <p className="text-body text-text-muted">{feeDay(p.paid_on)}</p>
            </div>
            <p className="text-section-title tabular-nums">No. {p.receipt_no}</p>
          </header>
          {p.cancelled && (
            <p className="rounded-md border border-status-error-border bg-status-error-subtle px-4 py-3 text-body-strong text-status-error">
              Cancelled: {p.cancel_reason}
            </p>
          )}
          <PrintFacts
            items={[
              ['Received from', p.student.name],
              ['Student ID', p.student.student_number],
              ['Class', `${p.student.faculty_name ?? '—'}, semester ${p.student.semester}`],
              ['Paid by', METHODS[p.method]],
              ['Reference', p.reference ?? '—'],
              ['Recorded by', p.received_by ?? '—'],
            ]}
          />
          <p className="flex justify-between gap-4 border-y border-border-default py-3 text-section-title">
            <span>Amount received</span>
            <span className={`tabular-nums ${p.cancelled ? 'line-through' : ''}`}>{money(p.amount)}</span>
          </p>
        </PrintSheet>
      )}
    </PrintPage>
  );
};

export default FeeReceiptPage;
