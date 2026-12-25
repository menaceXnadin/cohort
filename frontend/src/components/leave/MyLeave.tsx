import React, { useState } from 'react';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { useToast } from '@/hooks/use-toast';
import { api, type MyLeaveRequest } from '@/integrations/api/client';
import { confirmDialog } from '@/lib/confirmDialog';
import LeaveRequestDialog from './LeaveRequestDialog';
import { LEAVE_STATUS_LABELS, LEAVE_STATUS_VARIANTS, LEAVE_TYPES, leaveDates, leaveDays } from './format';
import BalanceText from './BalanceText';
import Pager from './Pager';

const PAGE = 20;

/** The signed-in student's or teacher's own leave. */
const MyLeave: React.FC<{ explanation: string }> = ({ explanation }) => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [asking, setAsking] = useState(false);
  const [page, setPage] = useState(0);
  const query = useQuery({
    queryKey: ['leave', 'me', page],
    queryFn: () => api.leave.getMine(page * PAGE, PAGE),
    placeholderData: keepPreviousData,
  });
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ['leave'] });
  const withdraw = useMutation({
    mutationFn: (id: number) => api.leave.withdraw(id),
    onSuccess: () => {
      toast({ title: 'Leave withdrawn' });
      refresh();
    },
    onError: (error: Error) => {
      toast({ title: 'Not withdrawn', description: error.message, variant: 'destructive' });
      refresh();
    },
  });
  const askWithdraw = async (leave: MyLeaveRequest) => {
    const go = await confirmDialog({
      title: 'Withdraw this leave?',
      description: `${LEAVE_TYPES[leave.leave_type]}, ${leaveDates(leave)}. You can send a new request afterwards.`,
      action: 'Withdraw',
    });
    if (go) withdraw.mutate(leave.id);
  };
  const data = query.data;
  return (
    <div className="mx-auto w-full max-w-5xl space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-page-title text-text-primary">Leave</h1>
          <p className="text-body text-text-muted">{explanation}</p>
        </div>
        <Button disabled={!data} onClick={() => setAsking(true)}>Request leave</Button>
      </div>
      {data?.balance && (
        <p className="text-body text-text-secondary">Taken this year: <BalanceText balance={data.balance} />. More days than allowed are unpaid.</p>
      )}
      {query.isError ? (
        <ErrorState title="Couldn't load your leave" message={query.error.message} onRetry={() => void query.refetch()} />
      ) : !data ? (
        <Skeleton className="h-64 w-full" />
      ) : data.total === 0 ? (
        <EmptyState title="No leave requests" description="Your requests and the decisions on them appear here." />
      ) : (
        <ul className="space-y-3">
          {data.requests.map((r) => {
            const note = r.cancellation_reason ?? r.decision_note;
            return (
              <li key={r.id}>
                <Card className="flex flex-wrap items-start justify-between gap-4 p-4">
                  <div className="min-w-0 flex-1 space-y-1">
                    <p className="text-body-strong text-text-primary">{leaveDates(r)}</p>
                    <p className="text-caption text-text-muted">{LEAVE_TYPES[r.leave_type]}, {leaveDays(r.days)}</p>
                    <p className="whitespace-pre-line break-words text-body text-text-secondary">{r.reason}</p>
                    {note && <p className="break-words text-body text-text-primary">Answer: {note}</p>}
                  </div>
                  <div className="flex items-center gap-3">
                    <Badge variant={LEAVE_STATUS_VARIANTS[r.status]}>{LEAVE_STATUS_LABELS[r.status]}</Badge>
                    {r.can_withdraw && (
                      <Button
                        variant="outline"
                        size="sm"
                        aria-label={`Withdraw leave for ${leaveDates(r)}`}
                        disabled={withdraw.isPending}
                        onClick={() => void askWithdraw(r)}
                      >
                        Withdraw
                      </Button>
                    )}
                  </div>
                </Card>
              </li>
            );
          })}
        </ul>
      )}
      {data && <Pager page={page} size={PAGE} total={data.total} onChange={setPage} />}
      {asking && data && (
        <LeaveRequestDialog
          limits={data}
          onClose={() => setAsking(false)}
          onSaved={() => {
            setAsking(false);
            setPage(0);
            refresh();
          }}
        />
      )}
    </div>
  );
};

export default MyLeave;
