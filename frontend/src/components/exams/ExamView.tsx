import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft16Regular, Print16Regular } from '@fluentui/react-icons';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { Textarea } from '@/components/ui/textarea';
import { ErrorState } from '@/components/feedback/ErrorState';
import { useToast } from '@/hooks/use-toast';
import { api, type ExamStudent } from '@/integrations/api/client';
import { confirmDialog } from '@/lib/confirmDialog';
import ExamDialog from './ExamDialog';
import { EXAM_STATUS_LABELS, examDay, examHours, standingText } from './format';

/** Allow or bar one student, with the reason they will see. */
const DecisionDialog: React.FC<{ student: ExamStudent; busy: boolean; onClose: () => void; onSave: (reason: string) => void }> = ({
  student, busy, onClose, onSave,
}) => {
  const [reason, setReason] = useState('');
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{student.allowed ? `Stop ${student.name} from sitting?` : `Let ${student.name} sit?`}</DialogTitle>
          <DialogDescription>This applies to this exam only. The student sees the reason.</DialogDescription>
        </DialogHeader>
        <div className="space-y-1.5">
          <Label htmlFor="decision-reason">Reason</Label>
          <Textarea id="decision-reason" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button
            variant={student.allowed ? 'destructive' : 'default'}
            disabled={!reason.trim() || busy}
            onClick={() => onSave(reason.trim())}
          >
            {student.allowed ? "Don't allow" : 'Allow'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

/** One exam: when, where, and its students with seat and permission to sit. */
const ExamView: React.FC<{ examId: number; onBack: () => void; printPath: string }> = ({
  examId, onBack, printPath,
}) => {
  const { toast } = useToast();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [deciding, setDeciding] = useState<ExamStudent | null>(null);
  const query = useQuery({ queryKey: ['exams', 'one', examId], queryFn: () => api.exams.get(examId) });
  const exam = query.data;
  const terms = useQuery({
    queryKey: ['exams', 'period', exam?.term_id],
    queryFn: () => api.exams.getClasses({ term_id: exam?.term_id, limit: 1 }),
    enabled: editing && exam !== undefined,
  });
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ['exams'] });
  const failed = (title: string) => (error: Error) => toast({ title, description: error.message, variant: 'destructive' });
  const decide = useMutation({
    mutationFn: ({ student, allowed, reason }: { student: ExamStudent; allowed: boolean | null; reason?: string }) =>
      api.exams.decide(examId, student.student_id, allowed, reason),
    onSuccess: () => {
      toast({ title: 'Saved' });
      setDeciding(null);
      refresh();
    },
    onError: failed('Not saved'),
  });
  const fill = useMutation({
    mutationFn: () => api.exams.fillSeats(examId),
    onSuccess: () => {
      toast({ title: 'Seats given' });
      refresh();
    },
    onError: failed('No seats given'),
  });
  const remove = useMutation({
    mutationFn: () => api.exams.remove(examId),
    onSuccess: () => {
      toast({ title: 'Exam removed' });
      onBack();
      void queryClient.invalidateQueries({ queryKey: ['exams', 'classes'] });
    },
    onError: failed('Not removed'),
  });

  const back = (
    <Button variant="ghost" size="sm" onClick={onBack}><ArrowLeft16Regular aria-hidden /> All exams</Button>
  );
  if (query.isError) {
    return (
      <div className="space-y-4">
        {back}
        <ErrorState title="Couldn't load the exam" message={query.error.message} onRetry={() => void query.refetch()} />
      </div>
    );
  }
  if (!exam) return <Skeleton className="h-96 w-full" />;

  const askRemove = async () => {
    const go = await confirmDialog({
      title: 'Remove this exam?',
      description: exam.status === 'published'
        ? 'The students are told it was cancelled. Seats and permissions given for it are lost.'
        : 'Seats and permissions given for it are lost.',
      action: 'Remove',
      destructive: true,
    });
    if (go) remove.mutate();
  };
  const unseated = exam.rooms.length > 0 ? exam.students.filter((s) => s.seat_no === null).length : 0;
  const barred = exam.students.filter((s) => !s.allowed).length;
  const clashes = exam.students.filter((s) => s.clash).length;
  const showWhy = exam.students.some((s) => s.basis !== null);
  return (
    <div className="space-y-4">
      {back}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="flex flex-wrap items-center gap-2 text-page-title text-text-primary">
            {exam.subject_name}
            <Badge variant={exam.status === 'published' ? 'success' : 'info'}>{EXAM_STATUS_LABELS[exam.status]}</Badge>
          </h1>
          <p className="text-body text-text-muted">
            {exam.subject_code} · {exam.faculty_name}, semester {exam.semester} · {exam.term_name}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {exam.rooms.length > 0 && exam.students.length > 0 && (
            <Button variant="outline" onClick={() => navigate(printPath)}><Print16Regular aria-hidden /> Sign-in sheet</Button>
          )}
          {exam.can_edit && (
            <>
              <Button variant="outline" disabled={remove.isPending} onClick={() => void askRemove()}>Remove</Button>
              <Button onClick={() => setEditing(true)}>Change</Button>
            </>
          )}
        </div>
      </div>
      <Card className="grid gap-4 p-4 sm:grid-cols-3">
        <div>
          <p className="text-caption text-text-muted">When</p>
          <p className="text-body-strong text-text-primary">{examDay(exam.exam_date)}</p>
          <p className="text-body tabular-nums text-text-secondary">{examHours(exam)}</p>
        </div>
        <div>
          <p className="text-caption text-text-muted">Rooms</p>
          {exam.rooms.length === 0 && <p className="text-body-strong text-text-primary">Not chosen yet</p>}
          {exam.rooms.map((r) => (
            <p key={r.room_id} className="text-body text-text-secondary">
              <span className="text-body-strong text-text-primary">{r.name}</span>, {r.invigilator_name ?? 'no invigilator yet'}
            </p>
          ))}
        </div>
        <div>
          <p className="text-caption text-text-muted">Students</p>
          <p className="text-body-strong text-text-primary">{exam.students.length}</p>
          <p className="text-body text-text-secondary">{barred === 0 ? 'All may sit' : `${barred} may not sit`}</p>
        </div>
      </Card>
      {unseated > 0 && (
        <div role="status" className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-status-warning-border bg-status-warning-subtle p-3">
          <p className="text-body text-text-primary">
            {unseated === 1 ? '1 student has no seat, because they joined later.' : `${unseated} students have no seat, because they joined later.`}
          </p>
          {exam.can_edit && <Button size="sm" disabled={fill.isPending} onClick={() => fill.mutate()}>Give seats</Button>}
        </div>
      )}
      {clashes > 0 && (
        <p role="status" className="rounded-lg border border-status-warning-border bg-status-warning-subtle p-3 text-body text-text-primary">
          {clashes === 1 ? '1 student has another exam at the same time.' : `${clashes} students have another exam at the same time.`} Move
          one of the exams, or arrange it with them.
        </p>
      )}
      {exam.students.length === 0 ? (
        <Card className="p-6 text-body text-text-secondary">
          {exam.term_started
            ? 'This class has no students.'
            : 'Classes are known once the term starts. Come back then and choose "Give seats".'}
        </Card>
      ) : (
        <Card className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Student</TableHead>
                <TableHead>Seat</TableHead>
                <TableHead>May sit</TableHead>
                {exam.can_decide && <TableHead><span className="sr-only">Actions</span></TableHead>}
              </TableRow>
            </TableHeader>
            <TableBody>
              {exam.students.map((s) => (
                <TableRow key={s.student_id}>
                  <TableCell>
                    <p className="text-body-strong text-text-primary">
                      {s.name} {s.retake && <Badge variant="secondary">Retake</Badge>}
                    </p>
                    <p className="text-caption text-text-muted">{s.student_number}</p>
                    {s.clash && <p className="text-caption text-status-warning">Sits {s.clash} at the same time</p>}
                  </TableCell>
                  <TableCell className="tabular-nums">{s.seat_no === null ? '—' : `${s.room}, seat ${s.seat_no}`}</TableCell>
                  <TableCell>
                    <Badge variant={s.allowed ? 'success' : 'destructive'}>{s.allowed ? 'Yes' : 'No'}</Badge>
                    {showWhy && <p className="mt-1 text-caption text-text-muted">{standingText(s, exam.minimum_percentage)}</p>}
                  </TableCell>
                  {exam.can_decide && (
                    <TableCell className="text-right">
                      {s.basis === 'decision' ? (
                        <Button
                          variant="ghost"
                          size="sm"
                          aria-label={`Undo the decision about ${s.name}`}
                          disabled={decide.isPending}
                          onClick={() => decide.mutate({ student: s, allowed: null })}
                        >
                          Undo
                        </Button>
                      ) : (
                        <Button
                          variant={s.allowed ? 'ghost' : 'outline'}
                          size="sm"
                          aria-label={s.allowed ? `Don't allow ${s.name}` : `Allow ${s.name}`}
                          onClick={() => setDeciding(s)}
                        >
                          {s.allowed ? "Don't allow" : 'Allow'}
                        </Button>
                      )}
                    </TableCell>
                  )}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Card>
      )}
      {deciding && (
        <DecisionDialog
          student={deciding}
          busy={decide.isPending}
          onClose={() => setDeciding(null)}
          onSave={(reason) => decide.mutate({ student: deciding, allowed: !deciding.allowed, reason })}
        />
      )}
      {editing && terms.data && (
        <ExamDialog
          target={exam}
          exam={exam}
          period={terms.data.terms.find((t) => t.id === exam.term_id)}
          onClose={() => setEditing(false)}
          onSaved={() => {
            setEditing(false);
            refresh();
          }}
        />
      )}
    </div>
  );
};

export default ExamView;
