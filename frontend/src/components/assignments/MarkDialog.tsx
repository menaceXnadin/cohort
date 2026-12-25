import React, { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { NumberField } from '@/components/fluent/fields';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Textarea } from '@/components/ui/textarea';
import { useToast } from '@/hooks/use-toast';
import { api, type Assignment, type StudentSubmission } from '@/integrations/api/client';
import FileButton from './FileButton';
import { showMoment } from './format';

interface MarkDialogProps {
  assignment: Assignment;
  student: StudentSubmission;
  canEdit: boolean;
  /** Opens the next work to mark; unset when there is none. */
  onNext?: () => void;
  onClose: () => void;
  onChanged: () => void;
}

/** What one student handed in, with the marks and feedback. */
const MarkDialog: React.FC<MarkDialogProps> = ({ assignment: a, student, canEdit, onNext, onClose, onChanged }) => {
  const { toast } = useToast();
  const [marks, setMarks] = useState<number | null>(student.mark?.marks ?? null);
  const [feedback, setFeedback] = useState(student.mark?.feedback ?? '');
  const [error, setError] = useState<string | null>(null);
  const work = useQuery({
    queryKey: ['assignments', 'work', a.id, student.student_id],
    queryFn: () => api.assignments.getWork(a.id, student.student_id),
    staleTime: 0,
    refetchOnWindowFocus: false, // the work on screen must stay the one being marked
  });
  const submission = work.data?.submission;
  const save = useMutation({
    mutationFn: (_next: boolean) =>
      api.assignments.mark(a.id, student.student_id, {
        marks: a.max_marks === null ? null : marks, feedback: feedback.trim(), seen_submitted_at: submission?.submitted_at ?? null,
      }),
    onSuccess: (_, next) => {
      toast({ title: `Saved. ${student.name} can see it now` });
      onChanged();
      if (next && onNext) onNext();
      else onClose();
    },
    onError: (e: Error) => {
      setError(e.message);
      void work.refetch(); // the student may have handed in again
      onChanged();
    },
  });
  const takeBack = useMutation({
    mutationFn: () => api.assignments.unmark(a.id, student.student_id),
    onSuccess: () => {
      toast({ title: `${student.name} can hand in again` });
      onChanged();
      onClose();
    },
    onError: (e: Error) => setError(e.message),
  });
  const busy = save.isPending || takeBack.isPending;
  const ready = !!work.data && !work.isFetching && (a.max_marks === null || (marks !== null && marks >= 0 && marks <= a.max_marks));
  const send = (next: boolean) => {
    setError(null);
    save.mutate(next);
  };

  return (
    <Dialog open onOpenChange={(open) => !open && !busy && onClose()}>
      <DialogContent className="max-h-[90dvh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{student.name}</DialogTitle>
          <DialogDescription>
            {student.student_number} · {a.title}
          </DialogDescription>
        </DialogHeader>
        {work.isError ? (
          <p role="alert" className="text-body text-status-error">{work.error.message}</p>
        ) : !work.data ? (
          <Skeleton className="h-40 w-full" />
        ) : submission ? (
          <section className="space-y-3" aria-label="Handed-in work">
            <div className="flex flex-wrap items-center gap-2 text-caption text-text-muted">
              Handed in {showMoment(submission.submitted_at)} {submission.late && <Badge variant="warning">Late</Badge>}
            </div>
            {submission.text && (
              <p className="max-h-72 overflow-y-auto whitespace-pre-line break-words rounded-md bg-surface-subtle px-4 py-3 text-body text-text-primary">
                {submission.text}
              </p>
            )}
            {submission.files.length > 0 && (
              <div className="flex flex-wrap gap-2">
                {submission.files.map((f) => (
                  <FileButton key={f.id} name={f.file_name} size={f.size_bytes} load={() => api.assignments.downloadWork(f.id)} />
                ))}
              </div>
            )}
          </section>
        ) : (
          <p className="rounded-md bg-surface-subtle px-4 py-3 text-body text-text-secondary">
            Nothing was handed in here. {canEdit && 'You can still give marks, for example for work on paper; the student can then no longer hand in.'}
          </p>
        )}
        {canEdit ? (
          <form
            id="mark-form"
            className="space-y-4"
            onSubmit={(e) => {
              e.preventDefault();
              if (ready && !busy) send(false);
            }}
          >
            {a.max_marks !== null && (
              <div className="space-y-1.5">
                <Label htmlFor="mark-marks">Marks (0 to {a.max_marks})</Label>
                <NumberField id="mark-marks" className="w-32" min={0} max={a.max_marks} step={0.5} value={marks} onChange={setMarks} />
              </div>
            )}
            <div className="space-y-1.5">
              <Label htmlFor="mark-feedback">Feedback (optional)</Label>
              <Textarea id="mark-feedback" rows={4} value={feedback} maxLength={5000} onChange={(e) => setFeedback(e.target.value)} />
            </div>
          </form>
        ) : (
          student.mark && (
            <div className="space-y-1 text-body text-text-primary">
              {student.mark.marks !== null && <p className="text-body-strong">{student.mark.marks} of {a.max_marks} marks</p>}
              {student.mark.feedback && <p className="whitespace-pre-line break-words">{student.mark.feedback}</p>}
            </div>
          )
        )}
        {error && <p role="alert" className="text-body text-status-error">{error}</p>}
        <DialogFooter className="gap-2">
          {canEdit && student.mark && (
            <Button variant="ghost" className="sm:mr-auto" disabled={busy} onClick={() => takeBack.mutate()}>
              Take the mark back
            </Button>
          )}
          <Button variant="outline" disabled={busy} onClick={onClose}>{canEdit ? 'Cancel' : 'Close'}</Button>
          {canEdit && (
            <Button type="submit" form="mark-form" variant={onNext ? 'outline' : 'default'} disabled={!ready || busy}>
              {save.isPending ? 'Saving…' : 'Save'}
            </Button>
          )}
          {canEdit && onNext && (
            <Button disabled={!ready || busy} onClick={() => send(true)}>Save and open next</Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default MarkDialog;
