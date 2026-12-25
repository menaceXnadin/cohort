import React from 'react';
import { useQuery } from '@tanstack/react-query';
import StudentSidebar from '@/components/StudentSidebar';
import { AccountFigures, Charges, Payments } from '@/components/fees/AccountTables';
import { Skeleton } from '@/components/ui/skeleton';
import { ErrorState } from '@/components/feedback/ErrorState';
import { api } from '@/integrations/api/client';

const StudentFeesPage: React.FC = () => {
  const query = useQuery({ queryKey: ['fees', 'me'], queryFn: () => api.fees.getMine() });
  const a = query.data;
  return (
    <StudentSidebar>
      <div className="mx-auto w-full max-w-5xl space-y-4">
        <div>
          <h1 className="text-page-title text-text-primary">My Fees</h1>
          <p className="text-body text-text-muted">Pay at the fees office or as it tells you. Payments appear here once the office records them.</p>
        </div>
        {query.isError ? (
          <ErrorState title="Couldn't load your fees" message={query.error.message} onRetry={() => void query.refetch()} />
        ) : !a ? (
          <Skeleton className="h-64 w-full" />
        ) : (
          <>
            <AccountFigures account={a} />
            <div className="grid items-start gap-4 lg:grid-cols-2">
              <Charges charges={a.charges} />
              <Payments payments={a.payments} receipts="/student/fees/receipts" />
            </div>
          </>
        )}
      </div>
    </StudentSidebar>
  );
};

export default StudentFeesPage;
