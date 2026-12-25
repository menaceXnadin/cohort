import React, { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { CheckmarkCircle20Filled, Copy16Regular } from '@fluentui/react-icons';
import ApplyForm from '@/components/admissions/ApplyForm';
import { longDate } from '@/components/admissions/format';
import PublicPage from '@/components/admissions/PublicPage';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { useToast } from '@/hooks/use-toast';
import { api } from '@/integrations/api/client';

const Sent: React.FC<{ reference: string; email: string; emailed: boolean }> = ({ reference, email, emailed }) => {
  const { toast } = useToast();
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(reference);
      toast({ title: 'Reference copied' });
    } catch {
      toast({ title: "Couldn't copy it", description: 'Write it down instead.', variant: 'destructive' });
    }
  };
  return (
    <Card className="space-y-4 p-6">
      <p className="flex items-center gap-2 text-body-strong text-status-success">
        <CheckmarkCircle20Filled aria-hidden /> We received your application.
      </p>
      <div>
        <p className="text-body text-text-secondary">Your reference</p>
        <div className="flex flex-wrap items-center gap-3">
          <p className="text-title-2 tabular-nums text-text-primary">{reference}</p>
          <Button variant="outline" onClick={() => void copy()}><Copy16Regular aria-hidden /> Copy</Button>
        </div>
      </div>
      <p className="text-body text-text-primary">
        {emailed ? (
          <>
            We are sending this reference to <span className="break-all">{email}</span>, and our answer when the office has decided.{' '}
            <strong className="font-semibold">Save it anyway:</strong> if no email arrives, you see our answer on this website with it, and we can't show it again.
          </>
        ) : (
          <><strong className="font-semibold">Save it now.</strong> We don't send emails. You see our answer on this website with this reference and {email}, and we can't show the reference again.</>
        )}
      </p>
      <Button asChild variant="outline">
        <Link to="/apply/status" state={{ reference, email }}>See your application</Link>
      </Button>
    </Card>
  );
};

/** Public: apply to the university. */
const ApplyPage: React.FC = () => {
  const [sent, setSent] = useState<{ reference: string; email: string; emailed: boolean } | null>(null);
  const query = useQuery({ queryKey: ['admissions', 'open'], queryFn: api.admissions.getOpen, refetchOnWindowFocus: false });
  // In braces: newer browsers return a promise, which React would take for a clean-up function.
  useEffect(() => { window.scrollTo(0, 0); }, [sent]);
  const offer = query.data;
  return (
    <PublicPage
      title={sent ? 'Application sent' : 'Apply to study'}
      intro={!sent && (
        <>
          Already applied?{' '}
          <Link to="/apply/status" className="text-brand-foreground hover:text-brand-foreground-hover hover:underline">See your application</Link>.
        </>
      )}
    >
      {sent ? (
        <Sent {...sent} />
      ) : query.isError ? (
        <ErrorState title="Couldn't load the form" message={query.error.message} onRetry={() => void query.refetch()} />
      ) : !offer ? (
        <Skeleton className="h-96 w-full" />
      ) : offer.rounds.length === 0 ? (
        <EmptyState
          title="Applications are closed"
          description={offer.next ? `${offer.next.name} opens on ${longDate(offer.next.opens_on)}.` : 'The next dates will be shown here.'}
        />
      ) : (
        <ApplyForm offer={offer} onDone={setSent} />
      )}
    </PublicPage>
  );
};

export default ApplyPage;
