import React from 'react';
import { useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { ErrorState } from '@/components/feedback/ErrorState';
import { useToast } from '@/hooks/use-toast';
import { api, type Loan } from '@/integrations/api/client';
import Catalogue from './Catalogue';
import LoanRow from './LoanRow';
import { countBooks, countDays, day, money } from './format';

const MyBooks: React.FC = () => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const query = useQuery({ queryKey: ['library', 'me'], queryFn: () => api.library.getMine() });
  const renew = useMutation({
    mutationFn: (loan: Loan) => api.library.renewOwn(loan.id),
    onSuccess: ({ due_on }) => toast({ title: `Renewed until ${day(due_on)}` }),
    onError: (error: Error) => toast({ title: 'Not renewed', description: error.message, variant: 'destructive' }),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: ['library'] }),
  });
  if (query.isError) return <ErrorState title="Couldn't load your books" message={query.error.message} onRetry={() => void query.refetch()} />;
  const me = query.data;
  if (!me) return <Skeleton className="h-64 w-full" />;
  return (
    <div className="space-y-4">
      <Card className="overflow-hidden">
        <div className="border-b border-border-subtle px-5 py-3">
          <h2 className="text-subheading text-text-primary">Borrowed now</h2>
          <p className="text-caption text-text-muted">
            You can have {countBooks(me.limit)} for {countDays(me.days)} each
            {me.fine_per_day > 0 && `. A late book costs ${money(me.fine_per_day)} a day`}.
          </p>
        </div>
        {me.loans.length === 0 ? (
          <p className="px-5 py-4 text-body text-text-muted">You have no library books.</p>
        ) : (
          <ul className="divide-y divide-border-subtle">
            {me.loans.map((loan) => (
              <LoanRow key={loan.id} loan={loan}>
                {loan.can_renew && (
                  <Button size="sm" variant="outline" disabled={renew.isPending} aria-label={`Renew ${loan.title}`} onClick={() => renew.mutate(loan)}>Renew</Button>
                )}
              </LoanRow>
            ))}
          </ul>
        )}
      </Card>
      {me.history.length > 0 && (
        <Card className="overflow-hidden">
          <h2 className="border-b border-border-subtle px-5 py-3 text-subheading text-text-primary">Earlier</h2>
          <ul className="divide-y divide-border-subtle">{me.history.map((loan) => <LoanRow key={loan.id} loan={loan} />)}</ul>
        </Card>
      )}
    </div>
  );
};

/** The library for a student or teacher: their books, and the catalogue. */
const MyLibrary: React.FC = () => {
  const [params, setParams] = useSearchParams();
  return (
    <Tabs
      className="mx-auto w-full max-w-5xl" value={params.get('tab') === 'catalogue' ? 'catalogue' : 'mine'}
      onValueChange={(next) => setParams(next === 'catalogue' ? { tab: next } : {})}
    >
      <div className="mb-4 space-y-4">
        <div>
          <h1 className="text-page-title text-text-primary">Library</h1>
          <p className="text-body text-text-muted">Find a book here, then borrow it at the library desk.</p>
        </div>
        <TabsList>
          <TabsTrigger value="mine">My books</TabsTrigger>
          <TabsTrigger value="catalogue">Catalogue</TabsTrigger>
        </TabsList>
      </div>
      <TabsContent value="mine" className="mt-0"><MyBooks /></TabsContent>
      <TabsContent value="catalogue" className="mt-0"><Catalogue /></TabsContent>
    </Tabs>
  );
};

export default MyLibrary;
