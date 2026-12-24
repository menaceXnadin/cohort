import React, { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft16Regular, Delete16Regular, DocumentArrowUp16Regular, Edit16Regular, Link16Regular } from '@fluentui/react-icons';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { useToast } from '@/hooks/use-toast';
import { api, type CourseMaterial, type ResultClassRef } from '@/integrations/api/client';
import { refToText } from '@/lib/classRef';
import { confirmDialog } from '@/lib/confirmDialog';
import MaterialDialog from './MaterialDialog';
import MaterialRow from './MaterialRow';

type Editing = { kind: 'file' | 'link'; material?: CourseMaterial };

/** The materials of one class, for its teachers and for admins. */
const ClassMaterialsView: React.FC<{ target: ResultClassRef; onBack: () => void }> = ({ target, onBack }) => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState<Editing | null>(null);
  const query = useQuery({ queryKey: ['materials', 'class', refToText(target)], queryFn: () => api.materials.getClass(target) });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['materials'] });
  const remove = useMutation({
    mutationFn: (id: number) => api.materials.remove(id),
    onSuccess: () => toast({ title: 'Material deleted' }),
    onError: (error: Error) => toast({ title: 'Not deleted', description: error.message, variant: 'destructive' }),
    onSettled: () => void refresh(),
  });
  const askRemove = async (m: CourseMaterial) => {
    const go = await confirmDialog({
      title: `Delete "${m.title}"?`,
      description: "Students can't open it any more. This can't be undone.",
      action: 'Delete',
      destructive: true,
    });
    if (go) remove.mutate(m.id);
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
        <ErrorState title="Couldn't load the materials" message={query.error.message} onRetry={() => void query.refetch()} />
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
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" onClick={() => setEditing({ kind: 'link' })}>
              <Link16Regular aria-hidden /> Add a link
            </Button>
            <Button onClick={() => setEditing({ kind: 'file' })}>
              <DocumentArrowUp16Regular aria-hidden /> Add a file
            </Button>
          </div>
        )}
      </div>
      {data.visible_from && (
        <p className="rounded-md bg-surface-subtle px-5 py-2 text-body text-text-secondary">
          Students see these materials when the term starts, on{' '}
          {new Date(`${data.visible_from}T00:00:00`).toLocaleDateString(undefined, { day: 'numeric', month: 'long', year: 'numeric' })}.
        </p>
      )}
      {data.materials.length === 0 ? (
        <EmptyState
          title="No materials yet"
          description={data.can_edit ? 'Add slides, notes or a link. Every student of this class can open them.' : 'Nothing was shared with this class.'}
        />
      ) : (
        <Card>
          <ul className="divide-y divide-border-subtle">
            {data.materials.map((m) => (
              <MaterialRow key={m.id} material={m}>
                {data.can_edit && (
                  <>
                    <Button
                      variant="ghost" size="sm" aria-label={`Change ${m.title}`}
                      onClick={() => setEditing({ kind: m.url ? 'link' : 'file', material: m })}
                    >
                      <Edit16Regular aria-hidden /> Change
                    </Button>
                    <Button
                      variant="ghost" size="sm" aria-label={`Delete ${m.title}`} disabled={remove.isPending}
                      onClick={() => void askRemove(m)}
                    >
                      <Delete16Regular aria-hidden /> Delete
                    </Button>
                  </>
                )}
              </MaterialRow>
            ))}
          </ul>
        </Card>
      )}
      {editing && (
        <MaterialDialog
          target={target}
          limits={data}
          {...editing}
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

export default ClassMaterialsView;
