import React, { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Textarea } from '@/components/ui/textarea';
import { ErrorState } from '@/components/feedback/ErrorState';
import { useToast } from '@/hooks/use-toast';
import { api, type LeaveDetail } from '@/integrations/api/client';
import BalanceText from './BalanceText';
import { ROLES, LEAVE_STATUS_LABELS, LEAVE_STATUS_VARIANTS, LEAVE_TYPES, leaveDates, leaveDays } from './format';

const absences = (n: number) => (n === 1 ? '1 absence' : `${n} absences`);

const effect = (d: LeaveDetail): string | null => {
  if (d.role === 'staff') return null;
  if (d.role === 'teacher') {
    return d.status === 'pending' || d.status === 'approved'
      ? 'Approving leave does not cancel these classes. A class can be cancelled on the Attendance page on its day.'
      : null;
  }
  if (d.status === 'approved') {
    return `${absences(d.excused ?? 0)} excused so far. Later classes on these days are excused too, unless the student attends.`;
  }
  if (d.status !== 'pending') return null;
  return d.absences
    ? `Approving excuses ${absences(d.absences)} already recorded on these days, and any later ones.`
    : 'If you approve, absences on these days count as excused.';
};

/** One request with what is needed to decide on it. */
const LeaveReviewDialog: React.FC<{ leaveId: number; onClose: () => void }> = ({ leaveId, onClose }) => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [note, setNote] = useState('');
  const query = useQuery({ queryKey: ['leave', 'detail', leaveId], queryFn: () => api.leave.get(leaveId) });
  const act = useMutation({
    mutationFn: (action: 'approve' | 'reject' | 'cancel') =>
      action === 'cancel' ? api.leave.cancel(leaveId, note.trim()) : api.leave.decide(leaveId, action === 'approve', note.trim()),
    onSuccess: (done) => {
      toast({ title: `Leave ${done.status}`, description: 'The person was notified.' });
      void queryClient.invalidateQueries({ queryKey: ['leave'] });
      void queryClient.invalidateQueries({ queryKey: ['session-register'] });
      onClose();
    },
    onError: (error: Error) => {
      toast({ title: 'Not saved', description: error.message, variant: 'destructive' });
      void queryClient.invalidateQueries({ queryKey: ['leave'] });
    },
  });
  const d = query.data;
  const pending = d?.status === 'pending';
  const open = pending || d?.status === 'approved';
  const info = d && effect(d);
  return (
    <Dialog open onOpenChange={(isOpen) => !isOpen && onClose()}>
      <DialogContent className="max-h-[90vh] max-w-xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{d ? `Leave of ${d.name}` : 'Leave'}</DialogTitle>
          <DialogDescription>
            {d && [ROLES[d.role], d.code, d.faculty_name, d.semester && `semester ${d.semester}`].filter(Boolean).join(', ')}
          </DialogDescription>
        </DialogHeader>
        {query.isError ? (
          <ErrorState title="Couldn't load the request" message={query.error.message} onRetry={() => void query.refetch()} />
        ) : !d ? (
          <Skeleton className="h-48 w-full" />
        ) : (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <p className="text-body-strong text-text-primary">{leaveDates(d)}</p>
                <p className="text-caption text-text-muted">{LEAVE_TYPES[d.leave_type]}, {leaveDays(d.days)}</p>
              </div>
              <Badge variant={LEAVE_STATUS_VARIANTS[d.status]}>{LEAVE_STATUS_LABELS[d.status]}</Badge>
            </div>
            <p className="whitespace-pre-line break-words rounded-md bg-surface-subtle p-3 text-body text-text-primary">{d.reason}</p>
            {d.decided_by && (
              <p className="break-words text-body text-text-secondary">
                {d.status === 'rejected' ? 'Rejected' : 'Approved'} by {d.decided_by}{d.decision_note ? `: ${d.decision_note}` : ''}
              </p>
            )}
            {d.cancelled_by && (
              <p className="break-words text-body text-text-secondary">
                Cancelled by {d.cancelled_by}{d.cancellation_reason ? `: ${d.cancellation_reason}` : ''}
              </p>
            )}
            {d.balance && (d.status === 'pending' || d.status === 'approved') && (
              <div className="rounded-md border border-border-subtle px-3 py-2 text-body text-text-secondary">
                <p>
                  {leaveDays(d.working_days ?? 0)} without days off and holidays
                  {d.unpaid_days ? <strong className="text-text-primary">, {d.unpaid_days} of them unpaid</strong> : ', all paid'}.
                </p>
                <p><BalanceText balance={d.balance} only={d.leave_type} /> in {d.start_date.slice(0, 4)}{d.status === 'pending' ? ', without this request' : ''}.</p>
              </div>
            )}
            {info && <p className="text-body text-text-secondary">{info}</p>}
            {d.classes && (
              <div className="space-y-1.5">
                <h3 className="text-body-strong text-text-primary">
                  {d.class_count === 0 ? 'No classes on these days' : `Classes on these days (${d.class_count})`}
                </h3>
                {d.classes.length > 0 && (
                  <ul className="max-h-48 divide-y divide-border-subtle overflow-y-auto rounded-md border border-border-subtle">
                    {d.classes.map((c) => (
                      <li key={`${c.date}-${c.start_time}-${c.subject_name}-${c.faculty_name}-${c.semester}`} className="flex flex-wrap justify-between gap-2 px-3 py-2 text-body">
                        <span className="text-text-primary">
                          {c.subject_name}
                          <span className="text-text-muted"> {c.faculty_name}, semester {c.semester}</span>
                        </span>
                        <span className="tabular-nums text-text-secondary">
                          {c.status === 'cancelled' && 'Cancelled, '}{leaveDates({ start_date: c.date, end_date: c.date })}, {c.start_time}–{c.end_time}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
            {d.other_requests.length > 0 && (
              <div className="space-y-1.5">
                <h3 className="text-body-strong text-text-primary">Other leave</h3>
                <ul className="space-y-1">
                  {d.other_requests.map((o) => (
                    <li key={o.id} className="flex flex-wrap justify-between gap-2 text-body text-text-secondary">
                      <span>{leaveDates(o)}, {LEAVE_TYPES[o.leave_type]}</span>
                      <span>{LEAVE_STATUS_LABELS[o.status]}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {open && (
              <div className="space-y-1.5">
                <Label htmlFor="leave-note">{pending ? 'Note (needed to reject)' : 'Reason (needed to cancel)'}</Label>
                <Textarea id="leave-note" value={note} maxLength={500} aria-describedby="leave-note-hint" onChange={(e) => setNote(e.target.value)} />
                <p id="leave-note-hint" className="text-caption text-text-muted">{d.name} can read this.</p>
              </div>
            )}
          </div>
        )}
        {open && (
          <DialogFooter>
            {pending ? (
              <>
                <Button variant="outline" disabled={!note.trim() || act.isPending} onClick={() => act.mutate('reject')}>Reject</Button>
                <Button disabled={act.isPending} onClick={() => act.mutate('approve')}>Approve</Button>
              </>
            ) : (
              <Button variant="destructive" disabled={!note.trim() || act.isPending} onClick={() => act.mutate('cancel')}>Cancel this leave</Button>
            )}
          </DialogFooter>
        )}
      </DialogContent>
    </Dialog>
  );
};

export default LeaveReviewDialog;
