import React, { useState } from 'react';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { SelectField } from '@/components/fluent/fields';
import Pager from '@/components/leave/Pager';
import { api } from '@/integrations/api/client';
import MonthStatus from './MonthStatus';
import { billMonths, money, monthName, today } from './format';

const PAGE = 24;

const StartMonthDialog: React.FC<{ started: string[]; onClose: () => void; onSaved: (id: number) => void }> = ({ started, onClose, onSaved }) => {
  const now = `${today().slice(0, 8)}01`;
  const months = billMonths().filter((m) => m <= now && !started.includes(m));
  const [month, setMonth] = useState(months[0] ?? '');
  const save = useMutation({ mutationFn: () => api.hr.startMonth(month), onSuccess: ({ id }) => onSaved(id) });
  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>Start a month</DialogTitle>
          <DialogDescription>Cohort calculates the salaries from the contracts and unpaid leave. Nobody is told until you finish the month.</DialogDescription>
        </DialogHeader>
        <div className="space-y-1.5">
          <Label htmlFor="salary-month">Month</Label>
          <SelectField id="salary-month" value={month} onChange={setMonth} options={months.map((m) => ({ value: m, label: monthName(m) }))} />
        </div>
        {save.isError && <p role="alert" className="text-body text-status-error">{save.error.message}</p>}
        <DialogFooter className="gap-2">
          <Button variant="outline" disabled={save.isPending} onClick={onClose}>Cancel</Button>
          <Button disabled={!month || save.isPending} onClick={() => save.mutate()}>Start</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

/** Salaries month by month. */
const SalaryMonths: React.FC<{ onOpen: (id: number) => void }> = ({ onOpen }) => {
  const queryClient = useQueryClient();
  const [page, setPage] = useState(0);
  const [starting, setStarting] = useState(false);
  const query = useQuery({ queryKey: ['hr', 'months', page], queryFn: () => api.hr.getMonths(page * PAGE, PAGE), placeholderData: keepPreviousData });
  const data = query.data;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-body text-text-muted">Check a month, finish it to write the payslips, then pay it at the bank.</p>
        <Button disabled={!data} onClick={() => setStarting(true)}>Start a month</Button>
      </div>
      {query.isError ? (
        <ErrorState title="Couldn't load the salaries" message={query.error.message} onRetry={() => void query.refetch()} />
      ) : !data ? (
        <Skeleton className="h-48 w-full" />
      ) : data.runs.length === 0 ? (
        <EmptyState title="No month yet" description="Start a month once people have contracts." />
      ) : (
        <>
          <Card className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Month</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead className="text-right">People</TableHead>
                  <TableHead className="text-right">Paid out</TableHead>
                  <TableHead><span className="sr-only">Actions</span></TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.runs.map((r) => (
                  <TableRow key={r.id}>
                    <TableCell className="whitespace-nowrap text-body-strong text-text-primary">{monthName(r.month)}</TableCell>
                    <TableCell><MonthStatus month={r} /></TableCell>
                    <TableCell className="text-right tabular-nums">{r.people ?? '—'}</TableCell>
                    <TableCell className="whitespace-nowrap text-right tabular-nums">{r.net === null ? '—' : money(r.net)}</TableCell>
                    <TableCell className="text-right">
                      <Button size="sm" variant="outline" aria-label={`Open ${monthName(r.month)}`} onClick={() => onOpen(r.id)}>Open</Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </Card>
          <Pager page={page} size={PAGE} total={data.total} onChange={setPage} />
        </>
      )}
      {starting && data && (
        <StartMonthDialog
          started={data.runs.map((r) => r.month)} onClose={() => setStarting(false)}
          onSaved={(id) => {
            void queryClient.invalidateQueries({ queryKey: ['hr', 'months'] });
            onOpen(id);
          }}
        />
      )}
    </div>
  );
};

export default SalaryMonths;
