import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft16Regular, Delete16Regular, Edit16Regular } from '@fluentui/react-icons';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { ErrorState } from '@/components/feedback/ErrorState';
import ReasonDialog from '@/components/fees/ReasonDialog';
import { leaveDates } from '@/components/leave/format';
import { useToast } from '@/hooks/use-toast';
import { api, type StaffContract, type StaffRecord } from '@/integrations/api/client';
import { confirmDialog } from '@/lib/confirmDialog';
import ContractDialog from './ContractDialog';
import LinkAccountDialog from './LinkAccountDialog';
import { ContractsCard, Facts, LeaveCard, PayslipsCard } from './RecordCards';
import RecordLeaveDialog from './RecordLeaveDialog';
import StaffDialog from './StaffDialog';
import StaffPhoto from './StaffPhoto';
import { STATES, STATE_VARIANTS, period } from './format';

type Open = { kind: 'change' | 'account' | 'leave' | 'new-contract' } | { kind: 'contract'; contract: StaffContract } | { kind: 'cancel-leave'; leave: StaffRecord['leave'][number] };

/** Everything about one person who works here. */
const StaffView: React.FC<{ staffId: number; onBack: () => void }> = ({ staffId, onBack }) => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState<Open | null>(null);
  const query = useQuery({ queryKey: ['hr', 'staff', staffId], queryFn: () => api.hr.get(staffId) });
  const close = () => setOpen(null);
  const done = (title: string) => {
    toast({ title });
    close();
    void queryClient.invalidateQueries({ queryKey: ['hr'] });
    void queryClient.invalidateQueries({ queryKey: ['leave'] });
  };
  const failed = (error: Error) => toast({ title: 'Not deleted', description: error.message, variant: 'destructive' });
  const removeContract = useMutation({ mutationFn: (id: number) => api.hr.removeContract(id), onSuccess: () => done('Contract deleted'), onError: failed });
  const remove = useMutation({
    mutationFn: () => api.hr.remove(staffId),
    onSuccess: () => {
      toast({ title: 'Record deleted' });
      onBack();
      void queryClient.invalidateQueries({ queryKey: ['hr', 'list'] });
    },
    onError: failed,
  });
  const askRemoveContract = async (c: StaffContract) => {
    const go = await confirmDialog({
      title: `Delete the contract as ${c.job_title}?`, action: 'Delete', destructive: true,
      description: `${period(c.starts_on, c.ends_on)}. If it ended an earlier contract, that one stays ended. When somebody leaves, set the last day instead.`,
    });
    if (go) removeContract.mutate(c.id);
  };
  const s = query.data;
  const askRemove = async () => {
    const go = await confirmDialog({
      title: `Delete the record of ${s?.name}?`, description: 'Only for a record made by mistake. Their account, if they have one, stays.', action: 'Delete', destructive: true,
    });
    if (go) remove.mutate();
  };
  return (
    <div className="space-y-4">
      <Button variant="ghost" size="sm" onClick={onBack}><ArrowLeft16Regular aria-hidden /> All staff</Button>
      {query.isError ? (
        <ErrorState title="Couldn't load the record" message={query.error.message} onRetry={() => void query.refetch()} />
      ) : !s ? (
        <Skeleton className="h-64 w-full" />
      ) : (
        <>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="flex min-w-0 gap-4">
              <StaffPhoto staff={s} />
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <h1 className="break-words text-page-title text-text-primary">{s.name}</h1>
                  <Badge variant={STATE_VARIANTS[s.state]}>{STATES[s.state]}</Badge>
                  {s.account === 'deactivated' && <Badge variant="warning">Account deactivated</Badge>}
                </div>
                <p className="break-words text-body text-text-muted">{[s.number, s.email ?? 'No account'].join(' · ')}</p>
              </div>
            </div>
            <div className="flex flex-wrap gap-2">
              {s.payslips.length === 0 && s.leave.length === 0 && <Button variant="outline" disabled={remove.isPending} onClick={() => void askRemove()}>Delete</Button>}
              {!s.account && <Button variant="outline" onClick={() => setOpen({ kind: 'account' })}>Connect account</Button>}
              {s.photo_at && (s.state === 'working' || s.state === 'starting') && (
                <Button asChild variant="outline"><Link to={`/app/staff/id-cards?staff=${s.id}`}>ID card</Link></Button>
              )}
              <Button variant="outline" onClick={() => setOpen({ kind: 'change' })}>Change</Button>
            </div>
          </div>
          {(s.phone || s.home_address || s.emergency_contact || s.pan_number || s.bank_account) && (
            <Card className="p-5">
              <Facts
                items={[
                  ['Phone', s.phone], ['Home address', s.home_address], ['In an emergency', s.emergency_contact], ['PAN', s.pan_number],
                  ['Bank account', s.bank_account && [s.bank_name, s.bank_account].filter(Boolean).join(', ')],
                ]}
              />
            </Card>
          )}
          <ContractsCard
            record={s}
            add={<Button size="sm" onClick={() => setOpen({ kind: 'new-contract' })}>{s.contracts.length ? 'New terms' : 'Add contract'}</Button>}
            actions={(c) => (
              <div className="flex gap-1">
                <Button size="icon-sm" variant="ghost" title="Change" aria-label={`Change the contract as ${c.job_title}`} onClick={() => setOpen({ kind: 'contract', contract: c })}>
                  <Edit16Regular aria-hidden />
                </Button>
                {!c.was_paid && (
                  <Button size="icon-sm" variant="ghost" title="Delete" aria-label={`Delete the contract as ${c.job_title}`} disabled={removeContract.isPending} onClick={() => void askRemoveContract(c)}>
                    <Delete16Regular aria-hidden />
                  </Button>
                )}
              </div>
            )}
          />
          <LeaveCard
            record={s}
            add={<Button size="sm" variant="outline" onClick={() => setOpen({ kind: 'leave' })}>Record leave</Button>}
            actions={(l) => l.status === 'approved' && (
              <Button size="sm" variant="outline" aria-label={`Cancel leave ${leaveDates(l)}`} onClick={() => setOpen({ kind: 'cancel-leave', leave: l })}>Cancel</Button>
            )}
          />
          <PayslipsCard record={s} path="/app/staff/payslips" />
          {open?.kind === 'change' && <StaffDialog staff={s} onClose={close} onSaved={() => done('Changes saved')} />}
          {open?.kind === 'account' && <LinkAccountDialog staff={s} onClose={close} onSaved={() => done('Account connected')} />}
          {open?.kind === 'leave' && <RecordLeaveDialog staff={s} onClose={close} onSaved={() => done('Leave recorded')} />}
          {open?.kind === 'new-contract' && <ContractDialog staffId={s.id} name={s.name} previous={s.contracts[0]} onClose={close} onSaved={() => done('Contract added')} />}
          {open?.kind === 'contract' && <ContractDialog staffId={s.id} name={s.name} contract={open.contract} onClose={close} onSaved={() => done('Changes saved')} />}
          {open?.kind === 'cancel-leave' && (
            <ReasonDialog
              title="Cancel this leave?" description={`${leaveDates(open.leave)}. The days count as worked again. Finished payslips stay as they are.`}
              action="Cancel the leave" hint={`${s.name} can read this.`} run={(reason) => api.hr.cancelLeave(s.id, open.leave.id, reason)}
              onClose={close} onDone={() => done('Leave cancelled')}
            />
          )}
        </>
      )}
    </div>
  );
};

export default StaffView;
