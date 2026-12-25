import React from 'react';
import { useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Certificate20Filled,
  Certificate20Regular,
  ClipboardTaskListLtr20Filled,
  ClipboardTaskListLtr20Regular,
  PersonCircle20Filled,
  PersonCircle20Regular,
  Receipt20Filled,
  Receipt20Regular,
} from '@fluentui/react-icons';
import ChangePasswordForm from '@/components/ChangePasswordForm';
import { AccountFigures, Charges, Payments } from '@/components/fees/AccountTables';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { SelectField } from '@/components/fluent/fields';
import GuardianAttendance from '@/components/guardian/GuardianAttendance';
import { AppShell, type NavGroup } from '@/components/layout/AppShell';
import { ResultsView } from '@/components/results/StudentResults';
import { Card } from '@/components/ui/card';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Switch } from '@/components/ui/switch';
import { useAuth } from '@/contexts/useAuth';
import { useToast } from '@/hooks/use-toast';
import { api, type GuardianStudent } from '@/integrations/api/client';

type Section = 'attendance' | 'results' | 'fees' | 'account';

const Results: React.FC<{ studentId: number }> = ({ studentId }) => {
  const query = useQuery({ queryKey: ['guardian', studentId, 'results'], queryFn: () => api.guardian.getResults(studentId) });
  if (query.isError) return <ErrorState title="Couldn't load the results" message={query.error.message} onRetry={() => void query.refetch()} />;
  return query.data ? <ResultsView record={query.data} /> : <Skeleton className="h-64 w-full" />;
};

const Fees: React.FC<{ studentId: number }> = ({ studentId }) => {
  const query = useQuery({ queryKey: ['guardian', studentId, 'fees'], queryFn: () => api.guardian.getFees(studentId) });
  if (query.isError) return <ErrorState title="Couldn't load the fees" message={query.error.message} onRetry={() => void query.refetch()} />;
  if (!query.data) return <Skeleton className="h-64 w-full" />;
  return (
    <div className="space-y-4">
      <AccountFigures account={query.data} />
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Charges charges={query.data.charges} />
        <Payments payments={query.data.payments} receipts={`/guardian/students/${studentId}/receipts`} />
      </div>
    </div>
  );
};

/** The evening email, switched on or off for each student. */
const EmailUpdates: React.FC<{ students: GuardianStudent[] }> = ({ students }) => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const save = useMutation({
    mutationFn: ({ id, on }: { id: number; on: boolean }) => api.guardian.setEmailUpdates(id, on),
    onSuccess: ({ email_updates }, { id }) =>
      queryClient.setQueryData<GuardianStudent[]>(['guardian', 'students'], (all) => all?.map((s) => (s.id === id ? { ...s, email_updates } : s))),
    onError: (error) => toast({ title: "Couldn't save it", description: error.message, variant: 'destructive' }),
  });
  return (
    <Card>
      <div className="border-b border-border-subtle px-5 py-4">
        <h2 className="text-subheading text-text-primary">Evening email</h2>
        <p className="text-caption text-text-muted">Missed classes, new results and fees. You get one only on days with news.</p>
      </div>
      <ul className="divide-y divide-border-subtle">
        {students.map((s) => (
          <li key={s.id} className="flex items-center justify-between gap-4 px-5 py-3">
            <Label htmlFor={`email-${s.id}`} className="min-w-0 break-words">{s.name}</Label>
            <Switch
              id={`email-${s.id}`} checked={!!s.email_updates} disabled={save.isPending}
              onCheckedChange={(on) => save.mutate({ id: s.id, on })}
            />
          </li>
        ))}
      </ul>
    </Card>
  );
};

const Account: React.FC<{ students: GuardianStudent[] }> = ({ students }) => (
  <>
    {students.some((s) => s.email_updates !== null) && <EmailUpdates students={students} />}
    <Card>
      <div className="border-b border-border-subtle px-5 py-4">
        <h2 className="text-subheading text-text-primary">Change password</h2>
        <p className="text-caption text-text-muted">You stay signed in here. Every other device is signed out.</p>
      </div>
      <ChangePasswordForm />
    </Card>
  </>
);

const TITLES: Record<Section, string> = { attendance: 'Attendance', results: 'Results', fees: 'Fees', account: 'My account' };

/** The guardian portal: one student's records, to look at only. `?student=` picks the student. */
const GuardianPage: React.FC<{ section: Section }> = ({ section }) => {
  const { user, signOut } = useAuth();
  const [params, setParams] = useSearchParams();
  const query = useQuery({ queryKey: ['guardian', 'students'], queryFn: () => api.guardian.getStudents() });
  const students = query.data ?? [];
  const student = students.find((s) => String(s.id) === params.get('student')) ?? students[0];
  const chosen = student && students.length > 1 ? `?student=${student.id}` : '';
  const navGroups: NavGroup[] = [{
    groupLabel: 'Guardian Portal',
    items: [
      { label: 'Attendance', to: `/guardian${chosen}`, icon: ClipboardTaskListLtr20Regular, activeIcon: ClipboardTaskListLtr20Filled, end: true },
      { label: 'Results', to: `/guardian/results${chosen}`, icon: Certificate20Regular, activeIcon: Certificate20Filled },
      { label: 'Fees', to: `/guardian/fees${chosen}`, icon: Receipt20Regular, activeIcon: Receipt20Filled },
      { label: 'My account', to: `/guardian/account${chosen}`, icon: PersonCircle20Regular, activeIcon: PersonCircle20Filled },
    ],
  }];

  let body: React.ReactNode;
  if (section === 'account') body = <Account students={students} />;
  else if (query.isError) body = <ErrorState title="Couldn't load your students" message={query.error.message} onRetry={() => void query.refetch()} />;
  else if (!query.data) body = <Skeleton className="h-64 w-full" />;
  else if (!student) body = <EmptyState title="No student to show" description="Ask the student office to link you to your student." />;
  else if (section === 'attendance') body = <GuardianAttendance key={student.id} studentId={student.id} />;
  else if (section === 'results') body = <Results studentId={student.id} />;
  else body = <Fees studentId={student.id} />;

  return (
    <AppShell roleLabel="Guardian" navGroups={navGroups} user={user} onSignOut={signOut} pageTitle={TITLES[section]}>
      <div className="mx-auto w-full max-w-5xl space-y-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div className="min-w-0">
            <h1 className="text-page-title text-text-primary">{TITLES[section]}</h1>
            {section !== 'account' && student && (
              <p className="text-body text-text-muted">
                {student.name} ({student.student_number}) · {student.faculty_name ?? '—'}, {student.graduated_on ? 'graduated' : `semester ${student.semester}`}
              </p>
            )}
          </div>
          {section !== 'account' && students.length > 1 && (
            <SelectField
              aria-label="Student" className="max-w-64" value={student?.id}
              options={students.map((s) => ({ value: s.id, label: s.name }))}
              onChange={(id) => setParams({ student: id }, { replace: true })}
            />
          )}
        </div>
        {body}
      </div>
    </AppShell>
  );
};

export default GuardianPage;
