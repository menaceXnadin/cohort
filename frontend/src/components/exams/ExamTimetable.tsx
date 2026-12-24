import React, { useState } from 'react';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { SelectField } from '@/components/fluent/fields';
import { useAuth } from '@/contexts/useAuth';
import { useToast } from '@/hooks/use-toast';
import { api, type ExamClass, type ExamStatus } from '@/integrations/api/client';
import type { Faculty } from '@/integrations/api/types';
import { confirmDialog } from '@/lib/confirmDialog';
import { hasPermission } from '@/lib/permissions';
import ExamDialog from './ExamDialog';
import { EXAM_STATUS_LABELS, examDay, examHours } from './format';

const PAGE = 50;
const ALL = 'all';
const VARIANTS = { not_scheduled: 'secondary', draft: 'info', published: 'success' } as const;

/** Every class of a term with its exam: schedule, open and publish. */
const ExamTimetable: React.FC<{ onOpen: (examId: number) => void }> = ({ onOpen }) => {
  const { user } = useAuth();
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [filters, setFilters] = useState({ term: '', faculty: ALL, semester: ALL, status: ALL });
  const [page, setPage] = useState(0);
  const [scheduling, setScheduling] = useState<ExamClass | null>(null);
  const mayChange = hasPermission(user, 'manage_exams');
  const chosen = (value: string) => (value === ALL ? undefined : Number(value));

  const faculties = useQuery<Faculty[]>({ queryKey: ['faculties'], queryFn: () => api.faculties.getAll() });
  const query = useQuery({
    queryKey: ['exams', 'classes', filters, page],
    queryFn: () =>
      api.exams.getClasses({
        term_id: filters.term || undefined,
        faculty_id: chosen(filters.faculty),
        semester: chosen(filters.semester),
        status: filters.status === ALL ? undefined : filters.status,
        skip: page * PAGE,
        limit: PAGE,
      }),
    placeholderData: keepPreviousData,
  });
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ['exams'] });
  const publish = useMutation({
    mutationFn: (termId: number) =>
      api.exams.publish({ term_id: termId, faculty_id: chosen(filters.faculty), semester: chosen(filters.semester) }),
    onSuccess: ({ published }) => {
      toast({ title: published === 1 ? '1 exam published' : `${published} exams published`, description: 'The students were notified.' });
      refresh();
    },
    onError: (error: Error) => toast({ title: 'Not published', description: error.message, variant: 'destructive' }),
  });

  if (query.isError) {
    return <ErrorState title="Couldn't load the exams" message={query.error.message} onRetry={() => void query.refetch()} />;
  }
  const data = query.data;
  const term = data?.terms.find((t) => t.id === data.term_id);
  const set = (name: keyof typeof filters) => (value: string) => {
    setFilters((f) => ({ ...f, [name]: value }));
    setPage(0);
  };
  const askPublish = async () => {
    if (!data?.term_id) return;
    const n = data.counts.draft;
    const go = await confirmDialog({
      title: n === 1 ? 'Publish 1 exam?' : `Publish ${n} exams?`,
      description: 'Students see the dates, rooms and seats at once and get a notification. You can still change an exam until it starts.',
      action: 'Publish',
    });
    if (go) publish.mutate(data.term_id);
  };
  const filtered = filters.faculty !== ALL || filters.semester !== ALL || filters.status !== ALL;
  return (
    <div className="space-y-4">
      <Card className="grid gap-4 p-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="space-y-1.5">
          <Label htmlFor="exams-term">Term</Label>
          <SelectField
            id="exams-term"
            value={filters.term || data?.term_id}
            onChange={set('term')}
            options={(data?.terms ?? []).map((t) => ({ value: t.id, label: t.name }))}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="exams-faculty">Faculty</Label>
          <SelectField
            id="exams-faculty"
            value={filters.faculty}
            onChange={set('faculty')}
            options={[{ value: ALL, label: 'All faculties' }, ...(faculties.data ?? []).map((f) => ({ value: f.id, label: f.name }))]}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="exams-semester">Semester</Label>
          <SelectField
            id="exams-semester"
            value={filters.semester}
            onChange={set('semester')}
            options={[{ value: ALL, label: 'All semesters' }, ...Array.from({ length: 8 }, (_, i) => ({ value: i + 1, label: `Semester ${i + 1}` }))]}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="exams-status">Status</Label>
          <SelectField
            id="exams-status"
            value={filters.status}
            onChange={set('status')}
            options={[
              { value: ALL, label: 'Any status' },
              ...(Object.keys(EXAM_STATUS_LABELS) as ExamStatus[]).map((value) => ({ value, label: EXAM_STATUS_LABELS[value] })),
            ]}
          />
        </div>
      </Card>

      {data && term && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-body text-text-secondary">
            {term.exam_start && term.exam_end
              ? `Exam period: ${examDay(term.exam_start)} to ${examDay(term.exam_end)}. `
              : 'Set the exam period of this term on the Semester Setup page before you schedule exams. '}
            {data.counts.published} published, {data.counts.draft} in draft, {data.counts.not_scheduled} not scheduled.
          </p>
          {mayChange && (
            <Button disabled={data.counts.draft === 0 || publish.isPending} onClick={() => void askPublish()}>
              {data.counts.draft === 0 ? 'Publish drafts' : data.counts.draft === 1 ? 'Publish 1 draft' : `Publish ${data.counts.draft} drafts`}
            </Button>
          )}
        </div>
      )}

      {!data ? (
        <Skeleton className="h-64 w-full" />
      ) : data.classes.length === 0 ? (
        <EmptyState
          isFiltered={filtered}
          title={filtered ? 'No classes match' : 'No classes in this term'}
          description={filtered ? 'Try other filters.' : 'Classes appear here once they are in the timetable of the term.'}
        />
      ) : (
        <Card className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Subject</TableHead>
                <TableHead>Class</TableHead>
                <TableHead>Exam</TableHead>
                <TableHead>Rooms</TableHead>
                <TableHead>Status</TableHead>
                <TableHead><span className="sr-only">Actions</span></TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.classes.map((c) => {
                const label = `${c.subject_name}, ${c.faculty_name} semester ${c.semester}`;
                return (
                  <TableRow key={`${c.faculty_id}-${c.semester}-${c.subject_id}`}>
                    <TableCell>
                      <p className="text-body-strong text-text-primary">{c.subject_name}</p>
                      <p className="text-caption text-text-muted">{c.subject_code}</p>
                    </TableCell>
                    <TableCell>{c.faculty_name}, semester {c.semester}</TableCell>
                    <TableCell className="tabular-nums">
                      {c.exam_date && c.start_time && c.end_time ? (
                        <>
                          <p>{examDay(c.exam_date)}</p>
                          <p className="text-caption text-text-muted">
                            {examHours({ start_time: c.start_time, end_time: c.end_time })}
                          </p>
                        </>
                      ) : '—'}
                    </TableCell>
                    <TableCell>{c.rooms.join(', ') || (c.exam_id ? 'No room yet' : '—')}</TableCell>
                    <TableCell><Badge variant={VARIANTS[c.status]}>{EXAM_STATUS_LABELS[c.status]}</Badge></TableCell>
                    <TableCell className="text-right">
                      {c.exam_id !== null ? (
                        <Button variant="outline" size="sm" aria-label={`Open ${label}`} onClick={() => onOpen(c.exam_id!)}>Open</Button>
                      ) : mayChange && (
                        <Button
                          variant="outline"
                          size="sm"
                          aria-label={`Schedule ${label}`}
                          disabled={!term?.exam_start}
                          onClick={() => setScheduling(c)}
                        >
                          Schedule
                        </Button>
                      )}
                    </TableCell>
                  </TableRow>
                );
              })}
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
      {scheduling && (
        <ExamDialog
          target={scheduling}
          period={term}
          onClose={() => setScheduling(null)}
          onSaved={() => {
            setScheduling(null);
            refresh();
          }}
        />
      )}
    </div>
  );
};

export default ExamTimetable;
