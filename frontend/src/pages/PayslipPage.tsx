import React from 'react';
import { useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { PrintFacts, PrintPage, PrintSheet } from '@/components/PrintPage';
import { day, money, monthName } from '@/components/hr/format';
import { api, type Payslip } from '@/integrations/api/client';

/** A payslip to print; `own` for the signed-in person's. */
const PayslipPage: React.FC<{ own?: boolean; back: (payslip?: Payslip) => string }> = ({ own = false, back }) => {
  const payslipId = Number(useParams().payslipId);
  const query = useQuery({ queryKey: ['hr', 'payslip', own, payslipId], queryFn: () => api.hr.getPayslip(payslipId, own) });
  const p = query.data;
  return (
    <PrintPage back={back(p)} query={query}>
      {p && (
        <PrintSheet>
          <header className="border-b border-border-default pb-4">
            <h1 className="text-page-title">Payslip</h1>
            <p className="text-body text-text-muted">{monthName(p.month)}</p>
          </header>
          <PrintFacts
            items={[
              ['Name', p.name],
              ['Staff number', p.number],
              ['Works as', [p.job_title, p.department].filter(Boolean).join(', ') || '—'],
              ['PAN', p.pan_number ?? '—'],
              ['Bank account', p.bank_account ? [p.bank_name, p.bank_account].filter(Boolean).join(', ') : '—'],
              ['Paid on', p.paid_on ? day(p.paid_on) : 'Not paid yet'],
            ]}
          />
          <table className="w-full text-body">
            <thead>
              <tr className="border-b border-border-default text-left text-caption-strong text-text-muted">
                <th scope="col" className="py-2 font-semibold">For</th>
                <th scope="col" className="py-2 text-right font-semibold">Amount</th>
              </tr>
            </thead>
            <tbody>
              {p.lines.map((x, i) => (
                <tr key={i} className="border-b border-border-subtle">
                  <td className="break-words py-2 pr-4">{x.label}</td>
                  <td className="whitespace-nowrap py-2 text-right tabular-nums">{money(x.amount)}</td>
                </tr>
              ))}
            </tbody>
            <tfoot className="text-text-secondary">
              <tr><th scope="row" className="pt-3 text-left font-normal">Pay</th><td className="pt-3 text-right tabular-nums">{money(p.gross)}</td></tr>
              <tr><th scope="row" className="py-1 text-left font-normal">Taken off</th><td className="py-1 text-right tabular-nums">{money(p.deductions)}</td></tr>
            </tfoot>
          </table>
          <p className="flex justify-between gap-4 border-y border-border-default py-3 text-section-title">
            <span>Paid out</span>
            <span className="tabular-nums">{money(p.net)}</span>
          </p>
        </PrintSheet>
      )}
    </PrintPage>
  );
};

export default PayslipPage;
