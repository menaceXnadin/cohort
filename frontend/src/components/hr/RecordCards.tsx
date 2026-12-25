import React from 'react';
import { Link } from 'react-router-dom';
import { Badge } from '@/components/ui/badge';
import { Card } from '@/components/ui/card';
import { LEAVE_STATUS_LABELS, LEAVE_STATUS_VARIANTS, LEAVE_TYPES, leaveDates, leaveDays } from '@/components/leave/format';
import type { StaffContract, StaffRecord } from '@/integrations/api/client';
import { KINDS, day, money, monthName, period } from './format';

const Section: React.FC<{ title: string; action?: React.ReactNode; children: React.ReactNode }> = ({ title, action, children }) => (
  <Card className="overflow-hidden">
    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border-subtle px-5 py-3">
      <h2 className="text-subheading text-text-primary">{title}</h2>
      {action}
    </div>
    {children}
  </Card>
);

const Nothing: React.FC<{ children: React.ReactNode }> = ({ children }) => <p className="px-5 py-4 text-body text-text-muted">{children}</p>;

/** Label and value pairs; empty ones are left out. */
export const Facts: React.FC<{ items: [label: string, value: string | null | undefined][] }> = ({ items }) => (
  <dl className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
    {items.filter(([, value]) => value).map(([label, value]) => (
      <div key={label} className="min-w-0">
        <dt className="text-caption text-text-muted">{label}</dt>
        <dd className="break-words text-body text-text-primary">{value}</dd>
      </div>
    ))}
  </dl>
);

interface ContractsCardProps {
  record: StaffRecord;
  add?: React.ReactNode;
  actions?: (contract: StaffContract) => React.ReactNode;
}

export const ContractsCard: React.FC<ContractsCardProps> = ({ record, add, actions }) => (
  <Section title="Contracts" action={add}>
    {record.contracts.length === 0 ? <Nothing>No contract yet.</Nothing> : (
      <ul className="divide-y divide-border-subtle">
        {record.contracts.map((c) => (
          <li key={c.id} className="flex flex-wrap items-start justify-between gap-3 px-5 py-3">
            <div className="min-w-0 flex-1 space-y-0.5">
              <div className="flex flex-wrap items-center gap-2 text-body-strong text-text-primary">
                {c.job_title}{c.department ? `, ${c.department}` : ''}
                {c.id === record.contract_id && record.state === 'working' && <Badge variant="success">Now</Badge>}
              </div>
              <p className="text-caption text-text-muted">{KINDS[c.kind]} · {period(c.starts_on, c.ends_on)}</p>
              <p className="break-words text-body tabular-nums text-text-secondary">
                Basic salary {money(c.basic_salary)}{c.pay_items.map((i) => `, ${i.label} ${money(i.amount)}`).join('')}
              </p>
              {c.note && <p className="whitespace-pre-line break-words text-body text-text-muted">{c.note}</p>}
            </div>
            {actions?.(c)}
          </li>
        ))}
      </ul>
    )}
  </Section>
);

interface LeaveCardProps {
  record: StaffRecord;
  add?: React.ReactNode;
  actions?: (leave: StaffRecord['leave'][number]) => React.ReactNode;
}

export const LeaveCard: React.FC<LeaveCardProps> = ({ record, add, actions }) => (
  <Section title="Leave" action={add}>
    <dl className="grid grid-cols-2 gap-4 border-b border-border-subtle px-5 py-4 sm:grid-cols-4">
      {record.balance.map((b) => (
        <div key={b.leave_type}>
          <dt className="text-caption text-text-muted">{LEAVE_TYPES[b.leave_type]}</dt>
          <dd className="text-body-strong tabular-nums text-text-primary">{b.allowed === null ? leaveDays(b.used) : `${b.used} of ${leaveDays(b.allowed)}`}</dd>
          {b.allowed !== null && b.used > b.allowed && <dd className="text-caption text-status-warning">{leaveDays(b.used - b.allowed)} unpaid</dd>}
        </div>
      ))}
      <p className="col-span-full text-caption text-text-muted">Taken in {record.leave_year}, without days off and holidays. More days than allowed are unpaid.</p>
    </dl>
    {record.leave.length === 0 ? <Nothing>No leave yet.</Nothing> : (
      <ul className="max-h-80 divide-y divide-border-subtle overflow-y-auto">
        {record.leave.map((l) => (
          <li key={l.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3">
            <div className="min-w-0">
              <p className="text-body text-text-primary">{leaveDates(l)}</p>
              <p className="text-caption text-text-muted">{LEAVE_TYPES[l.leave_type]}, {leaveDays(l.days)}</p>
            </div>
            <div className="flex items-center gap-2">
              <Badge variant={LEAVE_STATUS_VARIANTS[l.status]}>{LEAVE_STATUS_LABELS[l.status]}</Badge>
              {actions?.(l)}
            </div>
          </li>
        ))}
      </ul>
    )}
  </Section>
);

/** `path`: where a payslip opens, without its number. */
export const PayslipsCard: React.FC<{ record: StaffRecord; path: string }> = ({ record, path }) => (
  <Section title="Payslips">
    {record.payslips.length === 0 ? <Nothing>No payslips yet.</Nothing> : (
      <ul className="max-h-80 divide-y divide-border-subtle overflow-y-auto">
        {record.payslips.map((p) => (
          <li key={p.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3">
            <div>
              <Link to={`${path}/${p.id}`} className="text-body-strong text-brand-foreground underline-offset-2 hover:underline">{monthName(p.month)}</Link>
              <p className="text-caption text-text-muted">{p.paid_on ? `Paid on ${day(p.paid_on)}` : 'Not paid yet'}</p>
            </div>
            <p className="text-body-strong tabular-nums text-text-primary">{money(p.net)}</p>
          </li>
        ))}
      </ul>
    )}
  </Section>
);
