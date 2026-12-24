import React from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { useToast } from '@/hooks/use-toast';
import { api, type ClassPeriod } from '@/integrations/api/client';
import { confirmDialog } from '@/lib/confirmDialog';

const day = (iso: string | null) =>
  iso ? new Date(`${iso}T00:00:00`).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) : '';

const dates = (p: ClassPeriod) => {
  if (p.end_date) return `${day(p.start_date)} – ${day(p.end_date)}`;
  return p.start_date ? `Since ${day(p.start_date)}` : 'Current';
};

/** The classes (faculty + semester) a student has been in, newest first. */
const StudentClassHistory: React.FC<{ studentId: string }> = ({ studentId }) => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const undo = useMutation({
    mutationFn: () => api.students.update(studentId, { graduated_on: null }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['class-history', studentId] });
      void queryClient.invalidateQueries({ queryKey: ['students'] });
      toast({ title: 'Graduation undone', description: 'The student is back in their last class.' });
    },
    onError: (error) => toast({ title: 'Nothing was changed', description: error.message, variant: 'destructive' }),
  });
  const { data, isError } = useQuery({
    queryKey: ['class-history', studentId],
    queryFn: () => api.students.classHistory(studentId),
  });
  if (isError) return <p className="text-caption text-status-error">Could not load earlier classes.</p>;
  if (!data) return null;
  return (
    <div className="space-y-1.5">
      <h4 className="text-body-strong font-semibold text-text-primary">Classes so far</h4>
      <ol className="divide-y divide-border-subtle rounded-md border border-border-subtle">
        {data.map((p) => (
          <li key={`${p.start_date}-${p.end_date}`} className="flex flex-wrap justify-between gap-x-4 px-3 py-2 text-body">
            <span className="text-text-primary">{p.faculty_name ?? 'No faculty'}, semester {p.semester}</span>
            <span className="text-text-muted">{dates(p)}</span>
          </li>
        ))}
      </ol>
      {data[0]?.reason === 'graduated' && (
        <div className="flex flex-wrap items-center justify-between gap-2 text-body text-text-secondary">
          This student has graduated.
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={undo.isPending}
            onClick={async () => {
              if (await confirmDialog({
                title: 'Undo this graduation?',
                description: 'The student returns to their last class and appears on its registers again.',
                action: 'Undo graduation',
              })) undo.mutate();
            }}
          >
            Undo graduation
          </Button>
        </div>
      )}
    </div>
  );
};

export default StudentClassHistory;
