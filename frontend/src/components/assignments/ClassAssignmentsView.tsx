import React, { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Add16Regular, ArrowLeft16Regular, Delete16Regular, Edit16Regular } from '@fluentui/react-icons';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { useToast } from '@/hooks/use-toast';
import { api, type Assignment, type ResultClassRef } from '@/integrations/api/client';
import { refToText } from '@/lib/classRef';
import { confirmDialog } from '@/lib/confirmDialog';
import AssignmentDialog from './AssignmentDialog';
import { showMoment } from './format';

interface Props {
  target: ResultClassRef;
  onBack: () => void;
  onOpen: (assignmentId: number) => void;
}

/** The assignments of one class, for its teachers and for admins. */
const ClassAssignmentsView: React.FC<Props> = ({ target, onBack, onOpen }) => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState<{ assignment?: Assignment } | null>(null);
  const query = useQuery({ queryKey: ['assignments', 'class', refToText(target)], queryFn: () => api.assignments.getClass(target) });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['assignments'] });
  const remove = useMutation({
    mutationFn: (id: number) => api.assignments.remove(id),
    onSuccess: () => toast({ title: 'Assignment deleted' }),
    onError: (error: Error) => toast({ title: 'Not deleted', description: error.message, variant: 'destructive' }),
    onSettled: () => void refresh(),
  });
  const askRemove = async (a: Assignment) => {
    const go = await confirmDialog({
      title: `Delete "${a.title}"?`,
      description: "Students won't see it any more. This can't be undone.",
      action: 'Delete',
      destructive: true,
    });
    if (go) remove.mutate(a.id);
  };

  const back = (
    <Button variant="ghost" size="sm" onClick={onBack}>
      <ArrowLeft16Regular aria-hidden /> All classes
    </Button>
  );
  if (query.isError) {
    return (
      <div className="space-y-4">
        {back}
        <ErrorState title="Couldn't load the assignments" message={query.error.message} onRetry={() => void query.refetch()} />
      </div>
    );
  }
  const data = query.data;
  if (!data) return <Skeleton className="h-64 w-full" />;
  return (
    <div className="space-y-4">
      {back}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-page-title text-text-primary">{data.subject_name}</h1>
          <p className="text-body text-text-muted">
            {data.subject_code} · {data.faculty_name}, semester {data.semester} · {data.term_name}
          </p>
        </div>
        {data.can_edit && (
          <Button onClick={() => setEditing({})}>
            <Add16Regular aria-hidden /> New assignment
          </Button>
        )}
      </div>
      {data.visible_from && (
        <p className="rounded-md bg-surface-subtle px-5 py-2 text-body text-text-secondary">
          Students see these assignments when the term starts, on{' '}
          {new Date(`${data.visible_from}T00:00:00`).toLocaleDateString(undefined, { day: 'numeric', month: 'long', year: 'numeric' })}.
        </p>
      )}
      {data.assignments.length === 0 ? (
        <EmptyState
          title="No assignments yet"
          description={data.can_edit ? 'Set work with a due time. The class is told, and students hand it in here.' : 'No work was set for this class.'}
        />
      ) : (
        <Card>
          <ul className="divide-y divide-border-subtle">
            {data.assignments.map((a) => (
              <li key={a.id} className="flex flex-col gap-3 px-5 py-3 lg:flex-row lg:items-center">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2 text-body-strong text-text-primary">
                    <span className="min-w-0 break-words">{a.title}</span>
                    {a.to_mark > 0 && <Badge variant="info">{a.to_mark} to mark</Badge>}
                  </div>
                  <p className="text-caption text-text-muted">
                    {a.is_past_due ? 'Was due' : 'Due'} {showMoment(a.due_at)}
                    {a.max_marks !== null ? ` · ${a.max_marks} marks` : ' · feedback only'}
                  </p>
                  <p className="text-caption tabular-nums text-text-secondary">
                    {a.handed_in} of {data.students} handed in · {a.marked} marked
                  </p>
                </div>
                <div className="flex shrink-0 flex-wrap gap-2">
                  <Button variant="outline" size="sm" aria-label={`Open the work for ${a.title}`} onClick={() => onOpen(a.id)}>
                    Open
                  </Button>
                  {data.can_edit && (
                    <>
                      <Button variant="ghost" size="sm" aria-label={`Change ${a.title}`} onClick={() => setEditing({ assignment: a })}>
                        <Edit16Regular aria-hidden /> Change
                      </Button>
                      {a.handed_in + a.marked === 0 && (
                        <Button
                          variant="ghost" size="sm" aria-label={`Delete ${a.title}`} disabled={remove.isPending}
                          onClick={() => void askRemove(a)}
                        >
                          <Delete16Regular aria-hidden /> Delete
                        </Button>
                      )}
                    </>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </Card>
      )}
      {editing && (
        <AssignmentDialog
          cls={data}
          assignment={editing.assignment}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            void refresh();
          }}
        />
      )}
    </div>
  );
};

export default ClassAssignmentsView;
