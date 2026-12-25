import React from 'react';
import { useQuery } from '@tanstack/react-query';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { api } from '@/integrations/api/client';
import { ContractsCard, Facts, LeaveCard, PayslipsCard } from './RecordCards';

/** The signed-in teacher's or administrator's own staff record. */
const MyEmployment: React.FC<{ path: string }> = ({ path }) => {
  const query = useQuery({ queryKey: ['hr', 'me'], queryFn: () => api.hr.getMine() });
  const s = query.data;
  return (
    <div className="mx-auto w-full max-w-5xl space-y-4">
      <div>
        <h1 className="text-page-title text-text-primary">My employment</h1>
        <p className="text-body text-text-muted">Your contract, leave and payslips. Tell the staff office if something is wrong.</p>
      </div>
      {query.isError ? (
        <ErrorState title="Couldn't load your record" message={query.error.message} onRetry={() => void query.refetch()} />
      ) : s === undefined ? (
        <Skeleton className="h-64 w-full" />
      ) : s === null ? (
        <EmptyState title="You have no staff record yet" description="The staff office adds it." />
      ) : (
        <>
          <Card className="p-5">
            <Facts
              items={[
                ['Staff number', s.number], ['Phone', s.phone], ['Home address', s.home_address], ['In an emergency', s.emergency_contact], ['PAN', s.pan_number],
                ['Bank account', s.bank_account && [s.bank_name, s.bank_account].filter(Boolean).join(', ')],
              ]}
            />
          </Card>
          <PayslipsCard record={s} path={`${path}/payslips`} />
          <ContractsCard record={s} />
          <LeaveCard record={s} />
        </>
      )}
    </div>
  );
};

export default MyEmployment;
