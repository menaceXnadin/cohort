import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft16Regular, Dismiss16Regular } from '@fluentui/react-icons';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import Pager from '@/components/leave/Pager';
import { useDebounced } from '@/hooks/useDebounced';
import { useToast } from '@/hooks/use-toast';
import { api, type SalaryMonthDetail, type SalarySlip } from '@/integrations/api/client';
import { confirmDialog } from '@/lib/confirmDialog';
import { downloadCsv } from '@/lib/csv';
import ExtraDialog from './ExtraDialog';
import MonthStatus from './MonthStatus';
import PaidDialog from './PaidDialog';
import { count, money, monthName } from './format';

const PAGE = 50;

/** The salaries of one month: checked as a draft, then finished and paid. */
const SalaryView: React.FC<{ monthId: number; onBack: () => void }> = ({ monthId, onBack }) => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [typed, setTyped] = useState('');
  const [page, setPage] = useState(0);
  const [extraFor, setExtraFor] = useState<SalarySlip | null>(null);
  const [paying, setPaying] = useState(false);
  const search = useDebounced(typed.trim());
  const query = useQuery({
    queryKey: ['hr', 'month', monthId, search, page],
    queryFn: () => api.hr.getMonth(monthId, { search: search || undefined, skip: page * PAGE, limit: PAGE }),
    placeholderData: keepPreviousData,
  });
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ['hr'] });
  const done = (title: string, description?: string) => {
    toast({ title, description });
    setExtraFor(null);
    setPaying(false);
    refresh();
  };
  const act = useMutation({
    mutationFn: ({ run }: { run: () => Promise<string>; description?: string }) => run(),
    onSuccess: (title, { description }) => done(title, description),
    onError: (error: Error) => {
      toast({ title: 'Not done', description: error.message, variant: 'destructive' });
      refresh();
    },
  });
  const remove = useMutation({
    mutationFn: () => api.hr.removeMonth(monthId),
    onSuccess: () => {
      toast({ title: 'Draft deleted' });
      onBack();
      void queryClient.invalidateQueries({ queryKey: ['hr', 'months'] });
    },
    onError: (error: Error) => toast({ title: 'Not deleted', description: error.message, variant: 'destructive' }),
  });
  const m = query.data;
  const askFinish = async (seen: SalaryMonthDetail) => {
    const go = await confirmDialog({
      title: `Finish ${monthName(seen.month)}?`, action: 'Finish',
      description: `${count(seen.people, 'payslip')} over ${money(seen.net)} in total. Everybody with an account is told that their payslip is ready.`,
    });
    if (go) act.mutate({ run: async () => `${count((await api.hr.finishMonth(monthId, seen.net)).payslips, 'payslip')} written` });
  };
  const askReopen = async (seen: SalaryMonthDetail) => {
    const go = await confirmDialog({
      title: `Open ${monthName(seen.month)} again?`, action: 'Open again',
      description: 'The payslips disappear until you finish the month again. They are then calculated anew.',
    });
    if (go) act.mutate({ run: () => api.hr.reopenMonth(monthId).then(() => 'The month is a draft again') });
  };
  const askUnpaid = async () => {
    const go = await confirmDialog({ title: 'Not paid after all?', description: 'Takes back the recorded payment day.', action: 'Not paid' });
    if (go) act.mutate({ run: () => api.hr.setPaid(monthId, null).then(() => 'Payment day taken back') });
  };
  const download = (seen: SalaryMonthDetail) => act.mutate({
    run: async () => {
      const rows = await api.hr.getTransfers(monthId);
      downloadCsv(`salaries-${seen.month.slice(0, 7)}.csv`, [
        ['Staff number', 'Name', 'Bank', 'Account number', 'Amount'],
        ...rows.map((r) => [r.number, r.name, r.bank_name ?? '', r.bank_account ?? '', r.net.toFixed(2)]),
      ]);
      return 'Bank list saved';
    },
  });
  const draft = m?.status === 'draft';
  return (
    <div className="space-y-4">
      <Button variant="ghost" size="sm" onClick={onBack}><ArrowLeft16Regular aria-hidden /> All months</Button>
      {query.isError ? (
        <ErrorState title="Couldn't load the salaries" message={query.error.message} onRetry={() => void query.refetch()} />
      ) : !m ? (
        <Skeleton className="h-64 w-full" />
      ) : (
        <>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-page-title text-text-primary">Salaries {monthName(m.month)}</h1>
              <MonthStatus month={m} />
            </div>
            <div className="flex flex-wrap gap-2">
              {draft ? (
                <>
                  <Button variant="outline" disabled={remove.isPending} onClick={() => remove.mutate()}>Delete draft</Button>
                  <Button disabled={m.people === 0 || act.isPending} onClick={() => void askFinish(m)}>Finish</Button>
                </>
              ) : (
                <>
                  {!m.paid_on && <Button variant="outline" disabled={act.isPending} onClick={() => void askReopen(m)}>Open again</Button>}
                  <Button variant="outline" disabled={act.isPending} onClick={() => download(m)}>Bank list</Button>
                  {m.paid_on ? <Button variant="outline" disabled={act.isPending} onClick={() => void askUnpaid()}>Not paid</Button>
                    : <Button onClick={() => setPaying(true)}>Mark as paid</Button>}
                </>
              )}
            </div>
          </div>
          {m.people === 0 ? (
            <EmptyState title="Nobody has a contract in this month" description="Add contracts under Staff. They appear here by themselves." />
          ) : (
            <>
              <Card className="grid grid-cols-2 gap-4 p-5 sm:grid-cols-4">
                {[['People', m.people.toLocaleString()], ['Pay', money(m.gross)], ['Taken off', money(m.deductions)], ['Paid out', money(m.net)]].map(([label, value]) => (
                  <div key={label}>
                    <p className="text-caption text-text-muted">{label}</p>
                    <p className="break-words text-subheading tabular-nums text-text-primary">{value}</p>
                  </div>
                ))}
              </Card>
              {draft && <p className="text-body text-text-muted">The draft follows the contracts and leave until you finish it.</p>}
              {m.without_bank > 0 && (
                <p className="text-body text-text-secondary">{m.without_bank === 1 ? '1 person has' : `${m.without_bank.toLocaleString()} people have`} no bank account on record.</p>
              )}
              <div className="max-w-sm space-y-1.5">
                <Label htmlFor="slips-search">Name, staff number or job</Label>
                <Input
                  id="slips-search" value={typed} maxLength={100}
                  onChange={(e) => {
                    setTyped(e.target.value);
                    setPage(0);
                  }}
                />
              </div>
              {m.payslips.length === 0 ? <EmptyState isFiltered title="Nobody matches" description="Try other words." /> : (
                <Card className="overflow-x-auto">
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>Name</TableHead>
                        <TableHead>Pay</TableHead>
                        <TableHead className="text-right">Paid out</TableHead>
                        <TableHead><span className="sr-only">Actions</span></TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {m.payslips.map((p) => (
                        <TableRow key={p.staff_id}>
                          <TableCell className="min-w-36 align-top">
                            <Link to={`/app/staff?staff=${p.staff_id}`} className="text-body-strong text-text-primary underline-offset-2 hover:underline">{p.name}</Link>
                            <p className="text-caption text-text-muted">{[p.number, p.job_title].filter(Boolean).join(' · ')}</p>
                          </TableCell>
                          <TableCell className="min-w-64">
                            <ul>
                              {p.lines.map((x, i) => (
                                <li key={x.extra_id ?? `line-${i}`} className="flex items-center justify-between gap-3 text-body">
                                  <span className="flex min-w-0 items-center gap-1 break-words">
                                    {x.label}
                                    {draft && x.extra_id && (
                                      <Button
                                        size="icon-sm" variant="ghost" title="Remove" aria-label={`Remove ${x.label} of ${p.name}`} disabled={act.isPending}
                                        onClick={() => act.mutate({ run: () => api.hr.removeExtra(x.extra_id!).then(() => `${x.label} removed`) })}
                                      >
                                        <Dismiss16Regular aria-hidden />
                                      </Button>
                                    )}
                                  </span>
                                  <span className="whitespace-nowrap tabular-nums">{money(x.amount)}</span>
                                </li>
                              ))}
                            </ul>
                          </TableCell>
                          <TableCell className={`whitespace-nowrap text-right align-top text-body-strong tabular-nums ${p.net < 0 ? 'text-status-error' : 'text-text-primary'}`}>{money(p.net)}</TableCell>
                          <TableCell className="text-right align-top">
                            {draft ? <Button size="sm" variant="outline" aria-label={`One-off pay for ${p.name}`} onClick={() => setExtraFor(p)}>One-off pay</Button>
                              : <Button asChild size="sm" variant="outline"><Link to={`/app/staff/payslips/${p.payslip_id}`} aria-label={`Payslip of ${p.name}`}>Payslip</Link></Button>}
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </Card>
              )}
              <Pager page={page} size={PAGE} total={m.total} onChange={setPage} />
            </>
          )}
          {extraFor && <ExtraDialog month={m} slip={extraFor} onClose={() => setExtraFor(null)} onSaved={() => done('One-off pay saved')} />}
          {paying && <PaidDialog month={m} onClose={() => setPaying(false)} onSaved={() => done('Marked as paid')} />}
        </>
      )}
    </div>
  );
};

export default SalaryView;
