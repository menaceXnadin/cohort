import React, { useState } from 'react';
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query';
import StudentSidebar from '@/components/StudentSidebar';
import FileButton from '@/components/assignments/FileButton';
import HandInDialog from '@/components/assignments/HandInDialog';
import { showMoment } from '@/components/assignments/format';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { SelectField } from '@/components/fluent/fields';
import { api, type MyAssignment } from '@/integrations/api/client';

type Item = MyAssignment & { subject: string };

const StatusBadge: React.FC<{ a: Item }> = ({ a }) => {
  if (a.mark) return <Badge variant="success">Marked</Badge>;
  if (a.submission) return a.submission.late ? <Badge variant="warning">Handed in late</Badge> : <Badge variant="info">Handed in</Badge>;
  return a.is_past_due ? <Badge variant="destructive">{a.can_hand_in ? 'Overdue' : 'Missed'}</Badge> : null;
};

const AssignmentCard: React.FC<{ a: Item; onHandIn: () => void }> = ({ a, onHandIn }) => (
  <li className="space-y-3 px-5 py-4">
    <div className="flex flex-col gap-3 sm:flex-row sm:items-start">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2 text-body-strong text-text-primary">
          <span className="min-w-0 break-words">{a.title}</span>
          <StatusBadge a={a} />
        </div>
        <p className="text-caption text-text-muted">
          {a.subject} · {a.is_past_due ? 'was due' : 'due'} {showMoment(a.due_at)}
          {a.max_marks !== null && ` · ${a.max_marks} marks`}
        </p>
      </div>
      {a.can_hand_in && (
        <Button variant={a.submission ? 'outline' : 'default'} size="sm" aria-label={`${a.submission ? 'Change your work for' : 'Hand in'} ${a.title}`} onClick={onHandIn}>
          {a.submission ? 'Change' : 'Hand in'}
        </Button>
      )}
    </div>
    {a.instructions && <p className="whitespace-pre-line break-words text-body text-text-secondary">{a.instructions}</p>}
    {a.file_name && <FileButton name={a.file_name} size={a.size_bytes ?? 0} load={() => api.assignments.downloadTask(a.id)} />}
    {a.mark && (
      <div className="rounded-md bg-surface-subtle px-4 py-3">
        <p className="text-body-strong text-text-primary">
          {a.mark.marks !== null ? `${a.mark.marks} of ${a.max_marks} marks` : 'Your teacher answered'}
        </p>
        {a.mark.feedback && <p className="whitespace-pre-line break-words text-body text-text-secondary">{a.mark.feedback}</p>}
      </div>
    )}
    {a.submission && (
      <div className="space-y-2">
        <p className="text-caption text-text-muted">You handed this in {showMoment(a.submission.submitted_at)}.</p>
        {a.submission.text && <p className="line-clamp-3 whitespace-pre-line break-words text-body text-text-secondary">{a.submission.text}</p>}
        {a.submission.files.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {a.submission.files.map((f) => (
              <FileButton key={f.id} name={f.file_name} size={f.size_bytes} load={() => api.assignments.downloadWork(f.id)} />
            ))}
          </div>
        )}
      </div>
    )}
    {!a.submission && !a.mark && a.closed_reason && <p className="text-caption text-text-muted">{a.closed_reason}.</p>}
  </li>
);

const StudentAssignmentsPage: React.FC = () => {
  const queryClient = useQueryClient();
  const [term, setTerm] = useState('');
  const [openId, setOpenId] = useState<number | null>(null);
  const query = useQuery({
    queryKey: ['assignments', 'me', term],
    queryFn: () => api.assignments.getMine(term || undefined),
    placeholderData: keepPreviousData,
  });
  const data = query.data;
  const all: Item[] = (data?.subjects ?? [])
    .flatMap((s) => s.assignments.map((a) => ({ ...a, subject: s.subject_name })))
    .sort((x, y) => x.due_at.localeCompare(y.due_at));
  const isOpen = (a: Item) => a.can_hand_in && !a.submission;
  const sections = [
    { title: 'To hand in', items: all.filter(isOpen) },
    { title: 'Done and closed', items: all.filter((a) => !isOpen(a)).reverse() },
  ];
  const open = all.find((a) => a.id === openId);
  return (
    <StudentSidebar>
      <div className="mx-auto w-full max-w-5xl space-y-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-page-title text-text-primary">Assignments</h1>
            <p className="text-body text-text-muted">Hand in your work here and see your marks and feedback.</p>
          </div>
          {data && data.terms.length > 1 && (
            <SelectField
              aria-label="Term"
              className="w-full sm:w-56"
              value={term || data.term_id}
              onChange={setTerm}
              options={data.terms.map((t) => ({ value: t.id, label: t.name }))}
            />
          )}
        </div>
        {query.isError ? (
          <ErrorState title="Couldn't load your assignments" message={query.error.message} onRetry={() => void query.refetch()} />
        ) : !data ? (
          <Skeleton className="h-64 w-full" />
        ) : all.length === 0 ? (
          <EmptyState title="No assignments yet" description="Work appears here when a teacher sets it. You also get a notification." />
        ) : (
          sections.map(
            ({ title, items }) =>
              items.length > 0 && (
                <Card key={title} className="overflow-hidden">
                  <h2 className="border-b border-border-subtle px-5 py-3 text-subheading text-text-primary">
                    {title} <span className="tabular-nums text-text-muted">({items.length})</span>
                  </h2>
                  <ul className="divide-y divide-border-subtle">
                    {items.map((a) => <AssignmentCard key={a.id} a={a} onHandIn={() => setOpenId(a.id)} />)}
                  </ul>
                </Card>
              ),
          )
        )}
      </div>
      {data && open && (
        <HandInDialog
          key={open.id}
          assignment={open}
          limits={data}
          onClose={() => setOpenId(null)}
          onDone={() => {
            setOpenId(null);
            void queryClient.invalidateQueries({ queryKey: ['assignments'] });
          }}
        />
      )}
    </StudentSidebar>
  );
};

export default StudentAssignmentsPage;
