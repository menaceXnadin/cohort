import React, { useDeferredValue, useState } from 'react';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ChevronDown16Regular, ChevronRight16Regular, Warning20Regular } from '@fluentui/react-icons';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { Checkbox, NumberField, SelectField } from '@/components/fluent/fields';
import { useAuth } from '@/contexts/useAuth';
import { useToast } from '@/hooks/use-toast';
import { api, type PromotionPlan } from '@/integrations/api/client';
import type { Faculty } from '@/integrations/api/types';
import { confirmDialog } from '@/lib/confirmDialog';
import { hasPermission } from '@/lib/permissions';

const PAGE = 50;

/** Student id → the semester they stay in. */
type Repeating = Map<number, number>;

interface RepeatListProps {
  facultyId: number;
  semester: number;
  repeating: Repeating;
  onToggle: (studentId: number, repeats: boolean) => void;
  disabled: boolean;
}

/** The students of one class, with a tick for those who stay in it. */
const RepeatList: React.FC<RepeatListProps> = ({ facultyId, semester, repeating, onToggle, disabled }) => {
  const [text, setText] = useState('');
  const [limit, setLimit] = useState(PAGE);
  const search = useDeferredValue(text.trim());
  const query = useQuery({
    queryKey: ['promotion', facultyId, 'students', semester, search, limit],
    queryFn: () => api.promotions.getStudents(facultyId, { semester, search, limit }),
    placeholderData: keepPreviousData,
  });

  if (query.isError) return <ErrorState title="Couldn't load the students" onRetry={() => void query.refetch()} />;
  return (
    <div className="space-y-2">
      <Input
        aria-label={`Search semester ${semester}`}
        placeholder="Search by name or student ID"
        className="max-w-xs"
        maxLength={100}
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          setLimit(PAGE);
        }}
      />
      {!query.data ? (
        <Skeleton className="h-24 w-full" />
      ) : query.data.students.length === 0 ? (
        <p className="py-2 text-body text-text-muted">No students match.</p>
      ) : (
        <ul className="grid max-h-80 overflow-y-auto sm:grid-cols-2">
          {query.data.students.map((s) => (
            <li key={s.id}>
              <Checkbox
                label={`${s.name} (${s.student_id})`}
                checked={repeating.has(s.id)}
                disabled={disabled}
                onChange={(_, data) => onToggle(s.id, data.checked === true)}
              />
            </li>
          ))}
        </ul>
      )}
      {query.data && query.data.total > query.data.students.length && (
        limit < 200 ? (
          <Button variant="ghost" size="sm" onClick={() => setLimit(200)}>Show more</Button>
        ) : (
          <p className="text-caption text-text-muted">Showing the first 200 of {query.data.total} students. Search to find others.</p>
        )
      )}
    </div>
  );
};

/** One faculty: how long it lasts, who repeats, and the promotion itself. */
const FacultyPromotion: React.FC<{ plan: PromotionPlan }> = ({ plan }) => {
  const { user } = useAuth();
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [repeating, setRepeating] = useState<Repeating>(new Map());
  const [openClass, setOpenClass] = useState<number | null>(null);
  const [accepted, setAccepted] = useState<string[]>([]);
  const mayPromote = hasPermission(user, 'manage_students');

  const onError = (error: Error) => {
    toast({ title: 'Nothing was changed', description: error.message, variant: 'destructive' });
    void queryClient.invalidateQueries({ queryKey: ['promotion', plan.faculty_id] });
  };
  const setLength = useMutation({
    mutationFn: (semesters: number) => api.faculties.update(plan.faculty_id, { duration_semesters: semesters }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['promotion', plan.faculty_id] }),
    onError,
  });
  const promote = useMutation({
    mutationFn: () =>
      api.promotions.promote(plan.faculty_id, {
        repeating_student_ids: [...repeating.keys()],
        expected_students: plan.total_students,
        accepted_warnings: accepted,
      }),
    onSuccess: (done) => {
      toast({
        title: `${plan.faculty_name} promoted`,
        description: `Moved up: ${done.promoted}. Graduated: ${done.graduated}. Repeating: ${done.repeating}.`,
      });
      setRepeating(new Map());
      setAccepted([]);
      setOpenClass(null);
      void queryClient.invalidateQueries();
    },
    onError,
  });

  const staying = (semester: number) => [...repeating.values()].filter((s) => s === semester).length;
  const graduating = plan.classes
    .filter((c) => c.to_semester === null)
    .reduce((n, c) => n + c.students - staying(c.semester), 0);
  const moving = plan.total_students - repeating.size - graduating;

  const toggle = (semester: number) => (id: number, repeats: boolean) =>
    setRepeating((current) => {
      const next = new Map(current);
      if (repeats) next.set(id, semester);
      else next.delete(id);
      return next;
    });

  const start = async () => {
    const go = await confirmDialog({
      title: `Promote ${plan.faculty_name}?`,
      description: `From today. Moving up: ${moving}. Graduating: ${graduating}. Repeating: ${repeating.size}. There is no undo for the whole faculty; single students can be corrected on the Students page.`,
      action: 'Promote',
    });
    if (go) promote.mutate();
  };

  return (
    <div className="space-y-4">
      <Card className="flex flex-wrap items-end gap-4 p-4">
        <div className="space-y-1.5">
          <Label htmlFor="promotion-length">Length in semesters</Label>
          <NumberField
            id="promotion-length"
            className="w-32"
            min={1}
            max={8}
            value={plan.duration_semesters}
            disabled={setLength.isPending || !hasPermission(user, 'manage_academics')}
            onChange={(n) => n !== null && n !== plan.duration_semesters && setLength.mutate(n)}
          />
        </div>
        <p className="pb-1.5 text-body text-text-muted">
          Students who finish semester {plan.duration_semesters} graduate. Changing this saves right away.
        </p>
      </Card>

      {plan.classes.length === 0 ? (
        <EmptyState title="No students to promote" description="This faculty has no active students." />
      ) : (
        <>
          <Card className="overflow-hidden">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Class</TableHead>
                  <TableHead>Moves to</TableHead>
                  <TableHead className="text-right">Students</TableHead>
                  <TableHead className="text-right">Repeating</TableHead>
                  <TableHead><span className="sr-only">Choose who repeats</span></TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {plan.classes.map((c) => {
                  const open = openClass === c.semester;
                  return (
                    <React.Fragment key={c.semester}>
                      <TableRow>
                        <TableCell className="text-body-strong">Semester {c.semester}</TableCell>
                        <TableCell>{c.to_semester === null ? 'Graduates' : `Semester ${c.to_semester}`}</TableCell>
                        <TableCell className="text-right tabular-nums">{c.students}</TableCell>
                        <TableCell className="text-right tabular-nums">{staying(c.semester)}</TableCell>
                        <TableCell className="text-right">
                          <Button
                            variant="ghost"
                            size="sm"
                            aria-expanded={open}
                            onClick={() => setOpenClass(open ? null : c.semester)}
                          >
                            {open ? <ChevronDown16Regular aria-hidden /> : <ChevronRight16Regular aria-hidden />}
                            Choose who repeats
                          </Button>
                        </TableCell>
                      </TableRow>
                      {open && (
                        <TableRow className="hover:bg-transparent">
                          <TableCell colSpan={5} className="bg-surface-subtle">
                            <RepeatList
                              facultyId={plan.faculty_id}
                              semester={c.semester}
                              repeating={repeating}
                              onToggle={toggle(c.semester)}
                              disabled={!mayPromote || promote.isPending}
                            />
                          </TableCell>
                        </TableRow>
                      )}
                    </React.Fragment>
                  );
                })}
              </TableBody>
            </Table>
          </Card>

          {plan.warnings.map((w) => (
            <Alert key={w.code} variant="warning">
              <Warning20Regular aria-hidden />
              <AlertDescription>
                <p>{w.message}</p>
                <Checkbox
                  label="Promote anyway"
                  checked={accepted.includes(w.code)}
                  disabled={!mayPromote}
                  onChange={(_, data) =>
                    setAccepted((codes) => (data.checked ? [...codes, w.code] : codes.filter((code) => code !== w.code)))
                  }
                />
              </AlertDescription>
            </Alert>
          ))}

          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-body text-text-secondary">
              Moving up: {moving}. Graduating: {graduating}. Repeating: {repeating.size}.
            </p>
            <Button
              onClick={() => void start()}
              disabled={!mayPromote || promote.isPending || plan.warnings.some((w) => !accepted.includes(w.code))}
            >
              {promote.isPending ? 'Promoting…' : 'Promote'}
            </Button>
          </div>
        </>
      )}
    </div>
  );
};

const PromotionPage: React.FC = () => {
  const [facultyId, setFacultyId] = useState('');
  const faculties = useQuery<Faculty[]>({ queryKey: ['faculties'], queryFn: () => api.faculties.getAll() });
  const plan = useQuery({
    queryKey: ['promotion', Number(facultyId)],
    queryFn: () => api.promotions.getPlan(Number(facultyId)),
    enabled: facultyId !== '',
  });

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-page-title text-text-primary">Promotion</h1>
        <p className="text-body text-text-muted">
          When a term is over, move a faculty's classes to their next semester. Attendance stays with the class it was
          recorded in.
        </p>
      </div>
      <Card className="p-4">
        <div className="max-w-sm space-y-1.5">
          <Label htmlFor="promotion-faculty">Faculty</Label>
          <SelectField
            id="promotion-faculty"
            placeholder="Choose a faculty"
            value={facultyId}
            onChange={setFacultyId}
            options={(faculties.data ?? []).map((f) => ({ value: f.id, label: f.name }))}
          />
        </div>
      </Card>
      {facultyId === '' ? null : plan.isError ? (
        <ErrorState title="Couldn't load this faculty" message={plan.error.message} onRetry={() => void plan.refetch()} />
      ) : plan.data ? (
        <FacultyPromotion key={plan.data.faculty_id} plan={plan.data} />
      ) : (
        <Skeleton className="h-48 w-full" />
      )}
    </div>
  );
};

export default PromotionPage;
