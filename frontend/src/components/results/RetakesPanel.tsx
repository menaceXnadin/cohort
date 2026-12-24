import React, { useDeferredValue, useState } from 'react';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { SelectField } from '@/components/fluent/fields';
import { useAuth } from '@/contexts/useAuth';
import { useToast } from '@/hooks/use-toast';
import { api, type UnpassedSubject } from '@/integrations/api/client';
import type { Faculty } from '@/integrations/api/types';
import { confirmDialog } from '@/lib/confirmDialog';
import { hasPermission } from '@/lib/permissions';

const PAGE = 50;
const ALL = 'all';

const RegisterDialog: React.FC<{ item: UnpassedSubject; onClose: () => void; onDone: () => void }> = ({ item, onClose, onDone }) => {
  const { toast } = useToast();
  const [choice, setChoice] = useState('');
  const classes = useQuery({
    queryKey: ['results', 'retake-classes', item.subject_id],
    queryFn: () => api.results.getRetakeClasses(item.subject_id),
  });
  const chosen = choice === '' ? undefined : classes.data?.[Number(choice)];
  const register = useMutation({
    mutationFn: (target: NonNullable<typeof chosen>) => api.results.registerRetake(item.student_id, target),
    onSuccess: () => {
      toast({ title: 'Retake registered' });
      onDone();
    },
    onError: (error: Error) => toast({ title: 'Not registered', description: error.message, variant: 'destructive' }),
  });
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Register a retake of {item.subject_name}</DialogTitle>
          <DialogDescription>
            {item.name} gets new marks on the sheet of the class you choose. They aren't added to its attendance register.
          </DialogDescription>
        </DialogHeader>
        {classes.isError ? (
          <ErrorState title="Couldn't load the classes" onRetry={() => void classes.refetch()} />
        ) : !classes.data ? (
          <Skeleton className="h-16 w-full" />
        ) : classes.data.length === 0 ? (
          <p className="text-body text-text-secondary">
            No class has {item.subject_name} in the timetable of the current or an upcoming term.
          </p>
        ) : (
          <div className="space-y-1.5">
            <Label htmlFor="retake-class">Class</Label>
            <SelectField
              id="retake-class"
              placeholder="Choose a class"
              value={choice}
              onChange={setChoice}
              options={classes.data.map((c, i) => ({ value: i, label: `${c.term_name}: ${c.faculty_name}, semester ${c.semester}` }))}
            />
          </div>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button disabled={!chosen || register.isPending} onClick={() => chosen && register.mutate(chosen)}>Register</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

/** Students who failed a subject and haven't passed it since; register or cancel their retake. */
const RetakesPanel: React.FC = () => {
  const { user } = useAuth();
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [text, setText] = useState('');
  const [faculty, setFaculty] = useState(ALL);
  const [state, setState] = useState(ALL);
  const [page, setPage] = useState(0);
  const [registering, setRegistering] = useState<UnpassedSubject | null>(null);
  const search = useDeferredValue(text.trim());
  const mayChange = hasPermission(user, 'manage_results');

  const faculties = useQuery<Faculty[]>({ queryKey: ['faculties'], queryFn: () => api.faculties.getAll() });
  const query = useQuery({
    queryKey: ['results', 'retakes', search, faculty, state, page],
    queryFn: () =>
      api.results.getUnpassed({
        search,
        faculty_id: faculty === ALL ? undefined : faculty,
        registered: state === ALL ? undefined : state === 'yes',
        skip: page * PAGE,
        limit: PAGE,
      }),
    placeholderData: keepPreviousData,
  });
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ['results'] });
  const cancel = useMutation({
    mutationFn: (id: number) => api.results.cancelRetake(id),
    onSuccess: () => {
      toast({ title: 'Retake cancelled' });
      refresh();
    },
    onError: (error: Error) => toast({ title: 'Not cancelled', description: error.message, variant: 'destructive' }),
  });
  const askCancel = async (item: UnpassedSubject) => {
    if (!item.retake) return;
    const go = await confirmDialog({
      title: 'Cancel this retake?',
      description: `${item.name} will no longer be graded in ${item.subject_name} in ${item.retake.term_name}.`,
      action: 'Cancel retake',
      destructive: true,
    });
    if (go) cancel.mutate(item.retake.id);
  };
  const filter = (set: (value: string) => void) => (value: string) => {
    set(value);
    setPage(0);
  };

  const filtered = search !== '' || faculty !== ALL || state !== ALL;
  const data = query.data;
  return (
    <div className="space-y-4">
      <Card className="grid gap-4 p-4 sm:grid-cols-3">
        <div className="space-y-1.5">
          <Label htmlFor="retakes-search">Student</Label>
          <Input
            id="retakes-search"
            placeholder="Name or student ID"
            maxLength={100}
            value={text}
            onChange={(e) => filter(setText)(e.target.value)}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="retakes-faculty">Faculty</Label>
          <SelectField
            id="retakes-faculty"
            value={faculty}
            onChange={filter(setFaculty)}
            options={[{ value: ALL, label: 'All faculties' }, ...(faculties.data ?? []).map((f) => ({ value: f.id, label: f.name }))]}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="retakes-state">Retake</Label>
          <SelectField
            id="retakes-state"
            value={state}
            onChange={filter(setState)}
            options={[
              { value: ALL, label: 'All' },
              { value: 'no', label: 'Not registered' },
              { value: 'yes', label: 'Registered' },
            ]}
          />
        </div>
      </Card>

      {query.isError ? (
        <ErrorState title="Couldn't load the list" message={query.error.message} onRetry={() => void query.refetch()} />
      ) : !data ? (
        <Skeleton className="h-64 w-full" />
      ) : data.items.length === 0 ? (
        <EmptyState
          isFiltered={filtered}
          title={filtered ? 'Nobody matches' : 'Nobody has to retake a subject'}
          description={filtered ? 'Try other filters.' : 'Students who fail a published result appear here until they pass.'}
        />
      ) : (
        <Card className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Student</TableHead>
                <TableHead>Subject</TableHead>
                <TableHead>Last result</TableHead>
                <TableHead>Retake</TableHead>
                <TableHead><span className="sr-only">Actions</span></TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.items.map((item) => (
                <TableRow key={`${item.student_id}-${item.subject_id}`}>
                  <TableCell>
                    <p className="text-body-strong text-text-primary">{item.name}</p>
                    <p className="text-caption text-text-muted">{item.student_number}</p>
                  </TableCell>
                  <TableCell>
                    <p>{item.subject_name}</p>
                    <p className="text-caption text-text-muted">{item.subject_code}</p>
                  </TableCell>
                  <TableCell>
                    <Badge variant="destructive">{item.letter}</Badge> <span className="text-text-muted">{item.term_name}</span>
                  </TableCell>
                  <TableCell>
                    {item.retake
                      ? `${item.retake.term_name}, ${item.retake.faculty_name} semester ${item.retake.semester}`
                      : 'Not registered'}
                  </TableCell>
                  <TableCell className="text-right">
                    {mayChange && (item.retake ? (
                      <Button
                        variant="ghost"
                        size="sm"
                        aria-label={`Cancel the retake of ${item.name} in ${item.subject_name}`}
                        disabled={cancel.isPending}
                        onClick={() => void askCancel(item)}
                      >
                        Cancel
                      </Button>
                    ) : (
                      <Button
                        variant="outline"
                        size="sm"
                        aria-label={`Register ${item.name} to retake ${item.subject_name}`}
                        onClick={() => setRegistering(item)}
                      >
                        Register
                      </Button>
                    ))}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Card>
      )}
      {data && data.total > PAGE && (
        <div className="flex items-center justify-between gap-3">
          <p className="text-caption text-text-muted">
            {page * PAGE + 1}–{Math.min((page + 1) * PAGE, data.total)} of {data.total}
          </p>
          <div className="flex gap-2">
            <Button variant="outline" size="sm" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</Button>
            <Button variant="outline" size="sm" disabled={(page + 1) * PAGE >= data.total} onClick={() => setPage(page + 1)}>
              Next
            </Button>
          </div>
        </div>
      )}
      {registering && (
        <RegisterDialog
          item={registering}
          onClose={() => setRegistering(null)}
          onDone={() => {
            setRegistering(null);
            refresh();
          }}
        />
      )}
    </div>
  );
};

export default RetakesPanel;
