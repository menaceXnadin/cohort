import React, { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Link, useLocation } from 'react-router-dom';
import { ErrorCircle20Regular } from '@fluentui/react-icons';
import Field from '@/components/admissions/Field';
import { APPLICATION_STATUS_VARIANTS, longDate } from '@/components/admissions/format';
import PublicPage from '@/components/admissions/PublicPage';
import { MessageBar } from '@/components/attendance-admin/shared';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { api, type ApplicationStatus, type OwnApplication } from '@/integrations/api/client';
import { confirmDialog } from '@/lib/confirmDialog';

/** The same statuses as the office sees, said to the applicant. */
const STATUS: Record<ApplicationStatus, { label: string; text: (a: OwnApplication) => string }> = {
  submitted: { label: 'Received', text: () => 'The office has not decided yet. Look again later.' },
  waitlisted: { label: 'Waiting list', text: () => 'All seats are taken for now. You get one if somebody gives theirs up.' },
  accepted: { label: 'Accepted', text: (a) => `You have a place. The office will give you your student account. Classes start on ${longDate(a.starts_on)}.` },
  enrolled: {
    label: 'Enrolled',
    text: (a) => `You are a student now. Your student ID is ${a.student_number}. Choose your password with the link from the office. Classes start on ${longDate(a.starts_on)}.`,
  },
  rejected: { label: 'Not accepted', text: () => 'The university could not offer you a place.' },
  withdrawn: { label: 'Withdrawn', text: () => 'You withdrew this application. You can apply again while the round is open.' },
};

/** Public: what happened to an application. */
const ApplicationStatusPage: React.FC = () => {
  const from = useLocation().state as { reference: string; email: string } | null;
  const [own, setOwn] = useState({ reference: from?.reference ?? '', email: from?.email ?? '' });
  const look = useMutation({ mutationFn: api.admissions.getStatus });
  const withdraw = useMutation({ mutationFn: api.admissions.withdraw, onSuccess: (_, sent) => look.mutate(sent) });
  const a = look.data;
  const ready = !!own.reference.trim() && !!own.email.trim() && !look.isPending;
  const change = (values: Partial<typeof own>) => {
    setOwn((o) => ({ ...o, ...values }));
    look.reset();
    withdraw.reset();
  };
  const askWithdraw = async () => {
    const sure = await confirmDialog({
      title: 'Withdraw your application?',
      description: 'The university stops considering you, and a place you were given goes to somebody else.',
      action: 'Withdraw',
      destructive: true,
    });
    if (sure) withdraw.mutate(own);
  };
  const error = look.error ?? withdraw.error;
  return (
    <PublicPage title="Your application" intro="Enter the reference you got when you applied, and the email you used.">
      <Card className="p-5">
        <form
          className="grid items-end gap-4 sm:grid-cols-[1fr_1fr_auto]"
          onSubmit={(e) => {
            e.preventDefault();
            if (ready) look.mutate(own);
          }}
        >
          <Field id="status-reference" label="Reference">
            <Input id="status-reference" value={own.reference} maxLength={30} autoComplete="off" onChange={(e) => change({ reference: e.target.value })} />
          </Field>
          <Field id="status-email" label="Email">
            <Input id="status-email" type="email" autoComplete="email" value={own.email} maxLength={254} onChange={(e) => change({ email: e.target.value })} />
          </Field>
          <Button type="submit" disabled={!ready}>Show</Button>
        </form>
      </Card>
      <div aria-live="polite" className="space-y-4">
        {error && <MessageBar tone="error" icon={<ErrorCircle20Regular />}>{error.message}</MessageBar>}
        {a && (
          <Card className="space-y-4 p-5">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <h2 className="text-section-title text-text-primary">{a.full_name}</h2>
                <p className="text-body text-text-secondary">{a.faculty_name}, {a.round_name}</p>
              </div>
              <Badge variant={APPLICATION_STATUS_VARIANTS[a.status]}>{STATUS[a.status].label}</Badge>
            </div>
            <p className="text-body text-text-primary">{STATUS[a.status].text(a)}</p>
            {a.note && (
              <div>
                <p className="text-body-strong text-text-primary">From the office</p>
                <p className="whitespace-pre-line break-words text-body text-text-secondary">{a.note}</p>
              </div>
            )}
            <p className="text-caption text-text-muted">
              Sent on {longDate(a.submitted_at)}{a.decided_at && a.status !== 'withdrawn' ? `, answered on ${longDate(a.decided_at)}` : ''}
            </p>
            {a.can_withdraw && (
              <Button variant="outline" disabled={withdraw.isPending} onClick={() => void askWithdraw()}>Withdraw application</Button>
            )}
          </Card>
        )}
      </div>
      <p className="text-body text-text-secondary">
        Haven't applied yet? <Link to="/apply" className="text-brand-foreground hover:text-brand-foreground-hover hover:underline">Apply to study</Link>
      </p>
    </PublicPage>
  );
};

export default ApplicationStatusPage;
