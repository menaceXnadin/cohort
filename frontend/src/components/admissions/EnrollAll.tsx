import React, { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { ArrowDownload16Regular, CheckmarkCircle20Filled, Warning20Regular } from '@fluentui/react-icons';
import { MessageBar } from '@/components/attendance-admin/shared';
import { Button } from '@/components/ui/button';
import { useEmailEnabled } from '@/hooks/useEmailEnabled';
import { api, parseApiError, type EnrolledApplicant } from '@/integrations/api/client';
import { confirmDialog } from '@/lib/confirmDialog';
import { downloadCsv } from '@/lib/csv';

interface Outcome {
  enrolled: EnrolledApplicant[];
  failed: { name: string; reason: string }[];
  /** Why it stopped before the end. */
  stopped?: string;
}

const saveLinks = (people: EnrolledApplicant[]) =>
  downloadCsv('new-students.csv', [
    ['Student ID', 'Name', 'Email', 'Faculty', 'Link to choose a password'],
    ...people.map((p) => [p.student_number, p.full_name, p.email, p.faculty_name, p.setup_url]),
  ]);

/** Makes every accepted applicant of a round a student, one after the other, and saves their password links. */
const EnrollAll: React.FC<{ roundId: number; accepted: number }> = ({ roundId, accepted }) => {
  const queryClient = useQueryClient();
  const [count, setCount] = useState(0);
  const emails = useEmailEnabled();
  const run = useMutation({
    mutationFn: async (): Promise<Outcome> => {
      const out: Outcome = { enrolled: [], failed: [] };
      try {
        for (;;) {
          // Those enrolled leave the list; those that failed stay at its start.
          const page = await api.admissions.getApplications({ round_id: roundId, status: 'accepted', skip: out.failed.length, limit: 100 });
          if (page.applications.length === 0) return out;
          for (const a of page.applications) {
            try {
              out.enrolled.push(await api.admissions.enroll(a.id));
            } catch (error) {
              const { status, message } = parseApiError(error);
              if (status !== 409 && status !== 422) throw error;
              out.failed.push({ name: a.full_name, reason: message });
            }
            setCount(out.enrolled.length + out.failed.length);
          }
        }
      } catch (error) {
        return { ...out, stopped: parseApiError(error).message };
      }
    },
    onSuccess: ({ enrolled }) => {
      if (enrolled.length > 0) saveLinks(enrolled);
      void queryClient.invalidateQueries({ queryKey: ['admissions'] });
      void queryClient.invalidateQueries({ queryKey: ['students'] });
    },
  });
  const ask = async () => {
    const sure = await confirmDialog({
      title: accepted === 1 ? 'Enrol the accepted applicant?' : `Enrol all ${accepted} accepted applicants?`,
      description: `Each gets a student account${emails ? ' and an email with a link to choose a password' : ''}. Keep this page open: at the end you get a file with their password links, which are shown only once.`,
      action: 'Enrol',
    });
    if (!sure) return;
    setCount(0);
    run.mutate();
  };
  const result = run.data;
  const incomplete = !!result && (!!result.stopped || result.failed.length > 0);
  if (accepted === 0 && !run.isPending && !result) return null;
  return (
    <div className="space-y-3">
      {(accepted > 0 || run.isPending) && (
        <Button variant="outline" disabled={run.isPending} onClick={() => void ask()}>
          {run.isPending ? `Enrolling, ${count} of ${accepted}…` : `Enrol all accepted (${accepted})`}
        </Button>
      )}
      {result && (
        <MessageBar tone={incomplete ? 'warning' : 'success'} icon={incomplete ? <Warning20Regular /> : <CheckmarkCircle20Filled />}>
          <p>
            {result.enrolled.length === 1 ? '1 student enrolled.' : `${result.enrolled.length} students enrolled.`}
            {result.enrolled.length > 0 && ` The file has the link with which each chooses a password.${emails ? ' They also get one by email.' : ''}`}
            {result.stopped && ` It stopped early: ${result.stopped}`}
          </p>
          {result.failed.length > 0 && (
            <ul className="mt-1 list-disc pl-5">
              {result.failed.slice(0, 20).map((f, i) => <li key={i}>{f.name}: {f.reason}</li>)}
              {result.failed.length > 20 && <li>and {result.failed.length - 20} more</li>}
            </ul>
          )}
          {result.enrolled.length > 0 && (
            <Button variant="outline" size="sm" className="mt-2" onClick={() => saveLinks(result.enrolled)}>
              <ArrowDownload16Regular aria-hidden /> Save the file again
            </Button>
          )}
        </MessageBar>
      )}
    </div>
  );
};

export default EnrollAll;
