import React, { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft16Regular, ArrowUndo16Regular } from '@fluentui/react-icons';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { Textarea } from '@/components/ui/textarea';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { Checkbox, NumberField } from '@/components/fluent/fields';
import { useToast } from '@/hooks/use-toast';
import { api, type MarkEntry, type ResultClassRef, type ResultSheet, type ResultSheetStudent } from '@/integrations/api/client';
import { confirmDialog } from '@/lib/confirmDialog';
import { StatusBadge } from './StatusBadge';

type Marks = Omit<MarkEntry, 'student_id'>;

interface RowProps {
  student: ResultSheetStudent;
  marks: Marks;
  changed: boolean;
  internalMax: number;
  finalMax: number;
  editable: boolean;
  onChange: (student: ResultSheetStudent, change: Partial<Marks>) => void;
}

const MarksRow = React.memo<RowProps>(({ student, marks, changed, internalMax, finalMax, editable, onChange }) => (
  <TableRow>
    <TableCell>
      <p className="text-body-strong text-text-primary">{student.name}</p>
      <p className="text-caption text-text-muted">
        {student.student_number}
        {!student.in_class && ' · No longer in this class'}
        {student.retake && ' · Retake'}
        {student.earlier_internal &&
          ` · Internal marks last time: ${student.earlier_internal.marks} of ${student.earlier_internal.max}`}
      </p>
    </TableCell>
    <TableCell>
      {editable ? (
        <NumberField
          aria-label={`Internal marks of ${student.name}`}
          className="w-24"
          min={0}
          max={internalMax}
          step={0.5}
          value={marks.internal_marks}
          onChange={(internal_marks) => onChange(student, { internal_marks })}
        />
      ) : (
        marks.internal_marks ?? '—'
      )}
    </TableCell>
    <TableCell>
      {editable ? (
        <div className="flex items-center gap-2">
          <NumberField
            aria-label={`Final marks of ${student.name}`}
            className="w-24"
            min={0}
            max={finalMax}
            step={0.5}
            disabled={marks.final_absent}
            value={marks.final_marks}
            onChange={(final_marks) => onChange(student, { final_marks })}
          />
          <Checkbox
            label="Absent"
            aria-label={`${student.name} was absent from the final exam`}
            checked={marks.final_absent}
            onChange={(_, data) =>
              onChange(student, data.checked === true ? { final_absent: true, final_marks: null } : { final_absent: false })
            }
          />
        </div>
      ) : marks.final_absent ? (
        'Absent'
      ) : (
        marks.final_marks ?? '—'
      )}
    </TableCell>
    <TableCell className="text-right tabular-nums">
      {changed || student.percentage === null ? '—' : `${student.percentage}%`}
    </TableCell>
    <TableCell>
      {changed ? (
        <span className="text-caption text-text-muted">Not saved</span>
      ) : student.letter === null ? (
        '—'
      ) : (
        <Badge variant={student.passed ? 'secondary' : 'destructive'}>{student.letter}</Badge>
      )}
    </TableCell>
  </TableRow>
));
MarksRow.displayName = 'MarksRow';

const SendBackDialog: React.FC<{
  published: boolean;
  pending: boolean;
  onClose: () => void;
  onSend: (reason: string) => void;
}> = ({ published, pending, onClose, onSend }) => {
  const [reason, setReason] = useState('');
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Send the marks back?</DialogTitle>
          <DialogDescription>
            {published
              ? "Students won't see these results until you publish them again."
              : 'The teacher can change the marks and submit them again.'}
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-1.5">
          <Label htmlFor="send-back-reason">What needs to change?</Label>
          <Textarea id="send-back-reason" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button disabled={pending || reason.trim().length < 3} onClick={() => onSend(reason.trim())}>Send back</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

const NO_CHANGES: ReadonlyMap<number, Marks> = new Map();
const marksOf = (s: ResultSheetStudent): Marks => ({
  internal_marks: s.internal_marks, final_marks: s.final_marks, final_absent: s.final_absent,
});
const same = (a: Marks, b: Marks) =>
  a.internal_marks === b.internal_marks && a.final_marks === b.final_marks && a.final_absent === b.final_absent;

/** The marks of one class in one subject: enter, submit, publish or send back (the server says which). */
const ResultSheetEditor: React.FC<{ target: ResultClassRef; onBack: () => void }> = ({ target, onBack }) => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [changes, setChanges] = useState(NO_CHANGES);
  const [sendingBack, setSendingBack] = useState(false);
  const key = ['results', 'sheet', target.term_id, target.faculty_id, target.semester, target.subject_id];
  const query = useQuery({
    queryKey: key,
    queryFn: () => api.results.getSheet(target),
    refetchOnWindowFocus: false,
  });

  const dirty = changes.size > 0;
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);

  const run = useMutation({
    mutationFn: ({ action }: { action: () => Promise<ResultSheet>; done: string }) => action(),
    onSuccess: (sheet, { done }) => {
      queryClient.setQueryData(key, sheet);
      void queryClient.invalidateQueries({ queryKey: ['results', 'classes'] });
      setChanges(NO_CHANGES);
      setSendingBack(false);
      toast({ title: done });
    },
    onError: (error: Error) => {
      toast({ title: 'Nothing was changed', description: error.message, variant: 'destructive' });
      void queryClient.invalidateQueries({ queryKey: key });
    },
  });

  const change = React.useCallback((student: ResultSheetStudent, part: Partial<Marks>) => {
    setChanges((current) => {
      const saved = marksOf(student);
      const marks = { ...(current.get(student.student_id) ?? saved), ...part };
      const next = new Map(current);
      if (same(marks, saved)) next.delete(student.student_id);
      else next.set(student.student_id, marks);
      return next;
    });
  }, []);

  const back = async () => {
    const leave = !dirty || (await confirmDialog({
      title: 'Leave without saving?',
      description: `Marks changed but not saved: ${changes.size}.`,
      action: 'Leave',
      destructive: true,
    }));
    if (leave) onBack();
  };
  const save = () =>
    run.mutate({
      action: () => api.results.saveMarks(target, [...changes].map(([student_id, marks]) => ({ student_id, ...marks }))),
      done: 'Marks saved',
    });
  const submit = async () => {
    const go = await confirmDialog({
      title: 'Submit these marks?',
      description: "You can't change them after this unless they are sent back.",
      action: 'Submit',
    });
    if (go) run.mutate({ action: () => api.results.submit(target), done: 'Marks submitted' });
  };
  const publish = async () => {
    const go = await confirmDialog({
      title: 'Publish these results?',
      description: 'Every student of the class can then see their own result.',
      action: 'Publish',
    });
    if (go) run.mutate({ action: () => api.results.publish(target), done: 'Results published' });
  };

  const backButton = (
    <Button variant="ghost" size="sm" onClick={() => void back()}>
      <ArrowLeft16Regular aria-hidden /> All classes
    </Button>
  );
  if (query.isError) {
    return (
      <div className="space-y-4">
        {backButton}
        <ErrorState title="Couldn't load the marks" message={query.error.message} onRetry={() => void query.refetch()} />
      </div>
    );
  }
  if (!query.data) return <Skeleton className="h-64 w-full" />;

  const sheet = query.data;
  const { rules, students } = sheet;
  const complete = students.filter((s) => s.in_class && s.letter !== null).length;
  const expected = students.filter((s) => s.in_class).length;

  return (
    <div className="space-y-4">
      {backButton}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-page-title text-text-primary">{sheet.subject_name}</h1>
            <StatusBadge status={sheet.status} />
          </div>
          <p className="text-body text-text-muted">
            {sheet.faculty_name}, semester {sheet.semester} · {sheet.term_name}
            {sheet.teachers.length > 0 && ` · ${sheet.teachers.join(', ')}`}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {sheet.can_return && (
            <Button variant="outline" disabled={run.isPending} onClick={() => setSendingBack(true)}>
              <ArrowUndo16Regular aria-hidden /> Send back
            </Button>
          )}
          {sheet.can_publish && <Button disabled={run.isPending} onClick={() => void publish()}>Publish</Button>}
          {sheet.can_edit && (
            <>
              <Button variant="outline" disabled={!dirty || run.isPending} onClick={save}>Save</Button>
              <Button disabled={dirty || run.isPending || expected === 0 || complete < expected} onClick={() => void submit()}>
                Submit
              </Button>
            </>
          )}
        </div>
      </div>

      {sheet.note && (
        <Alert variant="warning">
          <AlertDescription>Sent back: {sheet.note}</AlertDescription>
        </Alert>
      )}
      <p className="text-body text-text-secondary">
        Students with complete marks: {complete} of {expected}.
        {rules.part_pass_percentage > 0 && ` To pass, a student needs ${rules.part_pass_percentage}% of each part.`}
        {sheet.can_edit && ' Save your changes, then submit when every student has marks.'}
      </p>

      {students.length === 0 ? (
        <EmptyState title="No students" description="Nobody was in this class in that term." />
      ) : (
        <Card className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Student</TableHead>
                <TableHead>Internal (of {rules.internal_max})</TableHead>
                <TableHead>Final (of {rules.final_max})</TableHead>
                <TableHead className="text-right">Total</TableHead>
                <TableHead>Grade</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {students.map((s) => (
                <MarksRow
                  key={s.student_id}
                  student={s}
                  marks={changes.get(s.student_id) ?? s}
                  changed={changes.has(s.student_id)}
                  internalMax={rules.internal_max}
                  finalMax={rules.final_max}
                  editable={sheet.can_edit}
                  onChange={change}
                />
              ))}
            </TableBody>
          </Table>
        </Card>
      )}

      {sendingBack && (
        <SendBackDialog
          published={sheet.status === 'published'}
          pending={run.isPending}
          onClose={() => setSendingBack(false)}
          onSend={(reason) => run.mutate({ action: () => api.results.sendBack(target, reason), done: 'Marks sent back' })}
        />
      )}
    </div>
  );
};

export default ResultSheetEditor;
