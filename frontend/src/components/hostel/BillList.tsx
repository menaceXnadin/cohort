import React, { useState } from 'react';
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowUndo16Regular } from '@fluentui/react-icons';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import ReasonDialog from '@/components/fees/ReasonDialog';
import Pager from '@/components/leave/Pager';
import { useToast } from '@/hooks/use-toast';
import { api, type HostelBill } from '@/integrations/api/client';
import ChargeDialog from './ChargeDialog';
import { count, day, money, monthName } from './format';

const PAGE = 50;

/** Months already charged, and charging another one. */
const BillList: React.FC = () => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [page, setPage] = useState(0);
  const [charging, setCharging] = useState(false);
  const [undoing, setUndoing] = useState<HostelBill | null>(null);
  const hostels = useQuery({ queryKey: ['hostel', 'list'], queryFn: () => api.hostel.getAll() });
  const query = useQuery({
    queryKey: ['hostel', 'bills', page],
    queryFn: () => api.hostel.getBills({ skip: page * PAGE, limit: PAGE }),
    placeholderData: keepPreviousData,
  });
  const done = (title: string, description?: string) => {
    toast({ title, description });
    setCharging(false);
    setUndoing(null);
    void queryClient.invalidateQueries({ queryKey: ['hostel'] });
    void queryClient.invalidateQueries({ queryKey: ['fees'] });
  };
  const data = query.data;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-body text-text-muted">The fees go on the students' fee accounts, where payments are recorded.</p>
        <Button disabled={!hostels.data?.length} onClick={() => setCharging(true)}>Charge a month</Button>
      </div>
      {query.isError ? (
        <ErrorState title="Couldn't load the fees" message={query.error.message} onRetry={() => void query.refetch()} />
      ) : !data ? (
        <Skeleton className="h-48 w-full" />
      ) : data.bills.length === 0 ? (
        <EmptyState title="No month is charged yet" description="Charge a month once the rooms have fees and residents." />
      ) : (
        <>
          <Card className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Month</TableHead>
                  <TableHead>Hostel</TableHead>
                  <TableHead className="text-right">Students</TableHead>
                  <TableHead className="text-right">Charged</TableHead>
                  <TableHead>Due</TableHead>
                  <TableHead><span className="sr-only">Actions</span></TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.bills.map((b) => (
                  <TableRow key={b.id}>
                    <TableCell className="whitespace-nowrap text-body-strong text-text-primary">{monthName(b.month)}</TableCell>
                    <TableCell>{b.hostel_name}</TableCell>
                    <TableCell className="text-right tabular-nums">{b.students}</TableCell>
                    <TableCell className="whitespace-nowrap text-right tabular-nums">{money(b.amount)}</TableCell>
                    <TableCell className="whitespace-nowrap">{day(b.due_on)}</TableCell>
                    <TableCell className="text-right">
                      <Button size="icon-sm" variant="ghost" title="Take the charges back" aria-label={`Take back ${monthName(b.month)} of ${b.hostel_name}`} onClick={() => setUndoing(b)}>
                        <ArrowUndo16Regular aria-hidden />
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </Card>
          <Pager page={page} size={PAGE} total={data.total} onChange={setPage} />
        </>
      )}
      {charging && hostels.data && <ChargeDialog hostels={hostels.data} onClose={() => setCharging(false)} onSaved={(n) => done(`${count(n, 'student')} charged`, 'They were notified.')} />}
      {undoing && (
        <ReasonDialog
          title={`Take back ${monthName(undoing.month)}?`}
          description={`${count(undoing.students, 'student')} of ${undoing.hostel_name} will no longer owe this fee. What they already paid stays on their account. You can charge the month again afterwards.`}
          action="Take the charges back"
          run={(reason) => api.hostel.undoBill(undoing.id, reason)}
          onClose={() => setUndoing(null)}
          onDone={() => done('Charges taken back')}
        />
      )}
    </div>
  );
};

export default BillList;
