import React, { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { SelectField } from '@/components/fluent/fields';
import { api, type ResultClassRef, type ResultStatus } from '@/integrations/api/client';
import type { Faculty } from '@/integrations/api/types';
import ResultSheetEditor from './ResultSheetEditor';
import { StatusBadge } from './StatusBadge';
import { STATUS_LABELS } from './statusLabels';

const PAGE = 50;
const ALL = 'all';

const refToText = (c: ResultClassRef) => [c.term_id, c.faculty_id, c.semester, c.subject_id].join('-');
const textToRef = (text: string | null): ResultClassRef | null => {
  const ids = (text ?? '').split('-').map(Number);
  if (ids.length !== 4 || !ids.every((n) => Number.isInteger(n) && n > 0)) return null;
  const [term_id, faculty_id, semester, subject_id] = ids;
  return { term_id, faculty_id, semester, subject_id };
};

const ClassList: React.FC<{ showFaculties: boolean; onOpen: (c: ResultClassRef) => void }> = ({ showFaculties, onOpen }) => {
  const [filters, setFilters] = useState({ term: '', faculty: ALL, semester: ALL, status: ALL });
  const [page, setPage] = useState(0);
  const faculties = useQuery<Faculty[]>({
    queryKey: ['faculties'], queryFn: () => api.faculties.getAll(), enabled: showFaculties,
  });
  const query = useQuery({
    queryKey: ['results', 'classes', filters, page],
    queryFn: () =>
      api.results.getClasses({
        term_id: filters.term || undefined,
        faculty_id: filters.faculty === ALL ? undefined : filters.faculty,
        semester: filters.semester === ALL ? undefined : filters.semester,
        status: filters.status === ALL ? undefined : filters.status,
        skip: page * PAGE,
        limit: PAGE,
      }),
    placeholderData: keepPreviousData,
  });
  const set = (name: keyof typeof filters) => (value: string) => {
    setFilters((f) => ({ ...f, [name]: value }));
    setPage(0);
  };

  if (query.isError) {
    return <ErrorState title="Couldn't load the classes" message={query.error.message} onRetry={() => void query.refetch()} />;
  }
  const data = query.data;
  const filtered = filters.faculty !== ALL || filters.semester !== ALL || filters.status !== ALL;
  return (
    <div className="space-y-4">
      <Card className="grid gap-4 p-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="space-y-1.5">
          <Label htmlFor="results-term">Term</Label>
          <SelectField
            id="results-term"
            value={filters.term || data?.term_id}
            onChange={set('term')}
            options={(data?.terms ?? []).map((t) => ({ value: t.id, label: t.name }))}
          />
        </div>
        {showFaculties && (
          <div className="space-y-1.5">
            <Label htmlFor="results-faculty">Faculty</Label>
            <SelectField
              id="results-faculty"
              value={filters.faculty}
              onChange={set('faculty')}
              options={[{ value: ALL, label: 'All faculties' }, ...(faculties.data ?? []).map((f) => ({ value: f.id, label: f.name }))]}
            />
          </div>
        )}
        <div className="space-y-1.5">
          <Label htmlFor="results-semester">Semester</Label>
          <SelectField
            id="results-semester"
            value={filters.semester}
            onChange={set('semester')}
            options={[{ value: ALL, label: 'All semesters' }, ...Array.from({ length: 8 }, (_, i) => ({ value: i + 1, label: `Semester ${i + 1}` }))]}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="results-status">Status</Label>
          <SelectField
            id="results-status"
            value={filters.status}
            onChange={set('status')}
            options={[
              { value: ALL, label: 'Any status' },
              ...(Object.keys(STATUS_LABELS) as ResultStatus[]).map((value) => ({ value, label: STATUS_LABELS[value] })),
            ]}
          />
        </div>
      </Card>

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
                <TableHead>Teacher</TableHead>
                <TableHead className="text-right">Students with marks</TableHead>
                <TableHead>Status</TableHead>
                <TableHead><span className="sr-only">Open</span></TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.classes.map((c) => (
                <TableRow key={refToText(c)}>
                  <TableCell>
                    <p className="text-body-strong text-text-primary">{c.subject_name}</p>
                    <p className="text-caption text-text-muted">{c.subject_code}</p>
                  </TableCell>
                  <TableCell>{c.faculty_name}, semester {c.semester}</TableCell>
                  <TableCell>{c.teachers.join(', ') || '—'}</TableCell>
                  <TableCell className="text-right tabular-nums">{c.students_entered}</TableCell>
                  <TableCell>
                    <StatusBadge status={c.status} />
                    {c.status === 'draft' && c.note && <p className="mt-1 text-caption text-text-muted">Sent back: {c.note}</p>}
                  </TableCell>
                  <TableCell className="text-right">
                    <Button
                      variant="outline"
                      size="sm"
                      aria-label={`Open ${c.subject_name}, ${c.faculty_name} semester ${c.semester}`}
                      onClick={() => onOpen(c)}
                    >
                      Open
                    </Button>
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
    </div>
  );
};

/** Class list and marks sheet. The open class is in the address (`?class=`), so Back and reload work. */
const ResultClasses: React.FC<{ showFaculties?: boolean; header: React.ReactNode }> = ({ showFaculties = false, header }) => {
  const [params, setParams] = useSearchParams();
  const open = textToRef(params.get('class'));
  if (open) return <ResultSheetEditor key={refToText(open)} target={open} onBack={() => setParams({})} />;
  return (
    <div className="space-y-4">
      {header}
      <ClassList showFaculties={showFaculties} onOpen={(c) => setParams({ class: refToText(c) })} />
    </div>
  );
};

export default ResultClasses;
