import React, { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ErrorCircle20Regular, Warning20Regular } from '@fluentui/react-icons';
import FileButton from '@/components/assignments/FileButton';
import { MessageBar } from '@/components/attendance-admin/shared';
import { ErrorState } from '@/components/feedback/ErrorState';
import SetupLink from '@/components/students/SetupLink';
import { PhotoFrame } from '@/components/students/StudentPhoto';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Textarea } from '@/components/ui/textarea';
import { useToast } from '@/hooks/use-toast';
import { api, parseApiError, type AdmissionDecision, type ApplicationDetail } from '@/integrations/api/client';
import { confirmDialog } from '@/lib/confirmDialog';
import { APPLICATION_STATUS_LABELS, APPLICATION_STATUS_VARIANTS, longDate } from './format';

const Photo: React.FC<{ id: number; name: string }> = ({ id, name }) => {
  const { data } = useQuery({ queryKey: ['admissions', 'photo', id], queryFn: () => api.admissions.getPhoto(id), staleTime: Infinity });
  const [url, setUrl] = useState<string>();
  useEffect(() => {
    if (!data) return;
    const made = URL.createObjectURL(data);
    setUrl(made);
    return () => URL.revokeObjectURL(made);
  }, [data]);
  return <PhotoFrame src={url} alt={`Photo of ${name}`} className="h-44 w-36" />;
};

const facts = (d: ApplicationDetail): [string, string][] => [
  ['Email', d.email],
  ['Phone', d.phone_number],
  ['Date of birth', longDate(d.date_of_birth)],
  ['Address', d.address],
  ['Parent or guardian', `${d.guardian_name}, ${d.guardian_phone}`],
  ['Last school', d.school],
  ['Qualification', `${d.qualification}, ${d.completed_year}`],
  ['Final grade', d.grade],
];

const DECISIONS: { decision: AdmissionDecision; label: string }[] = [
  { decision: 'rejected', label: 'Reject' },
  { decision: 'waitlisted', label: 'Waiting list' },
  { decision: 'accepted', label: 'Accept' },
];

/** One application: read it, decide, and make an accepted person a student. */
const ApplicationDialog: React.FC<{ applicationId: number; onClose: () => void }> = ({ applicationId, onClose }) => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [typed, setTyped] = useState<string | null>(null);
  const query = useQuery({ queryKey: ['admissions', 'application', applicationId], queryFn: () => api.admissions.getApplication(applicationId) });
  const d = query.data;
  const note = typed ?? d?.decision_note ?? '';
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['admissions'] });

  const decide = useMutation({
    mutationFn: (body: { decision: AdmissionDecision; over_seats?: boolean }) =>
      api.admissions.decide(applicationId, { ...body, note: note.trim() || null }),
    onSuccess: (_, { decision }) => {
      toast({ title: `${APPLICATION_STATUS_LABELS[decision]}: ${d?.full_name}` });
      void refresh();
      onClose();
    },
    onError: async (error, { decision }) => {
      if (parseApiError(error).code !== 'no_seats_left') {
        void refresh();
        return;
      }
      decide.reset();
      if (await confirmDialog({ title: 'Accept one more than the seats?', description: error.message, action: 'Accept anyway' })) {
        decide.mutate({ decision, over_seats: true });
      }
    },
  });
  const enroll = useMutation({
    mutationFn: () => api.admissions.enroll(applicationId),
    onSettled: () => {
      void refresh();
      void queryClient.invalidateQueries({ queryKey: ['students'] });
    },
  });
  const askEnroll = async () => {
    const sure = await confirmDialog({
      title: `Enrol ${d?.full_name}?`,
      description: `This makes a student account with the photo and details from the application${d?.emails_applicant ? ', and emails them a link to choose a password' : ''}. The decision can no longer be changed.`,
      action: 'Enrol',
    });
    if (sure) enroll.mutate();
  };

  const busy = decide.isPending || enroll.isPending;
  const open = !!d && !enroll.data && d.status !== 'withdrawn' && d.status !== 'enrolled';
  const error = decide.error ?? enroll.error;
  return (
    <Dialog open onOpenChange={(isOpen) => !isOpen && !busy && onClose()}>
      <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{d?.full_name ?? 'Application'}</DialogTitle>
          <DialogDescription>{d && `${d.faculty_name}, sent on ${longDate(d.submitted_at)}, reference ${d.reference}`}</DialogDescription>
        </DialogHeader>
        {query.isError ? (
          <ErrorState title="Couldn't load the application" message={query.error.message} onRetry={() => void query.refetch()} />
        ) : !d ? (
          <Skeleton className="h-64 w-full" />
        ) : (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center gap-2 text-body text-text-secondary">
              <Badge variant={APPLICATION_STATUS_VARIANTS[d.status]}>{APPLICATION_STATUS_LABELS[d.status]}</Badge>
              {d.decided_by && d.decided_at && <span>Decided by {d.decided_by} on {longDate(d.decided_at)}</span>}
              {d.student_number && <span>Student ID {d.student_number}</span>}
            </div>
            <div className="flex flex-col gap-4 sm:flex-row">
              <Photo id={d.id} name={d.full_name} />
              <dl className="grid min-w-0 flex-1 content-start gap-x-4 gap-y-1.5 sm:grid-cols-[auto_1fr]">
                {facts(d).map(([label, value]) => (
                  <React.Fragment key={label}>
                    <dt className="text-body text-text-muted">{label}</dt>
                    <dd className="mb-1.5 min-w-0 break-words text-body text-text-primary sm:mb-0">{value}</dd>
                  </React.Fragment>
                ))}
              </dl>
            </div>
            <div className="space-y-1.5">
              <h3 className="text-body-strong text-text-primary">Documents</h3>
              <div className="flex flex-wrap gap-2">
                {d.files.map((f) => <FileButton key={f.id} name={f.file_name} size={f.size_bytes} load={() => api.admissions.downloadFile(f.id)} />)}
              </div>
              <p className="text-caption text-text-muted">These files come from outside the university. Open them with care.</p>
            </div>
            {d.email_in_use && !enroll.data && (
              <MessageBar tone="warning" icon={<Warning20Regular />}>{d.email} already has an account in Cohort, so this person can't be enrolled with it.</MessageBar>
            )}
            {enroll.data && <SetupLink name={d.full_name} url={enroll.data.setup_url} expiresAt={enroll.data.link_expires_at} />}
            {open ? (
              <div className="space-y-1.5">
                <Label htmlFor="decision-note">Note to the applicant (needed to reject)</Label>
                <Textarea id="decision-note" value={note} maxLength={1000} aria-describedby="decision-note-hint" onChange={(e) => setTyped(e.target.value)} />
                <p id="decision-note-hint" className="text-caption text-text-muted">
                  {d.full_name} reads it on the website{d.emails_applicant && ' and gets it by email 10 minutes after you decide'}. {d.seats === null ? `${d.taken} accepted, no limit.` : `${d.taken} of ${d.seats} seats taken.`}
                </p>
              </div>
            ) : (
              d.decision_note && <p className="whitespace-pre-line break-words rounded-md bg-surface-subtle p-3 text-body text-text-primary">{d.decision_note}</p>
            )}
            {error && <MessageBar tone="error" icon={<ErrorCircle20Regular />}>{error.message}</MessageBar>}
          </div>
        )}
        {open && (
          <DialogFooter className="gap-2">
            {DECISIONS.filter(({ decision }) => decision !== d.status).map(({ decision, label }) => (
              <Button
                key={decision}
                variant={decision === 'accepted' ? 'default' : 'outline'}
                disabled={busy || (decision === 'rejected' && !note.trim())}
                onClick={() => decide.mutate({ decision })}
              >
                {label}
              </Button>
            ))}
            {d.status === 'accepted' && <Button disabled={busy || d.email_in_use} onClick={() => void askEnroll()}>{enroll.isPending ? 'Enrolling…' : 'Enrol as student'}</Button>}
          </DialogFooter>
        )}
      </DialogContent>
    </Dialog>
  );
};

export default ApplicationDialog;
