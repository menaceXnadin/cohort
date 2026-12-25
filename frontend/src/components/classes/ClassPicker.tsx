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
import { api, type ClassPage, type ResultClassRef } from '@/integrations/api/client';
import type { Faculty } from '@/integrations/api/types';
import { refToText, textToRef } from '@/lib/classRef';

const PAGE = 50;
const ALL = 'all';

interface ClassListProps<K extends string> {
  /** What is counted per class, also the first part of the query key. */
  counted: K;
  countLabel: string;
  load: (params: Record<string, string | number | undefined>) => Promise<ClassPage<K>>;
  showFaculties?: boolean;
}

const ClassList = <K extends string>({
  counted, countLabel, load, showFaculties = false, onOpen,
}: ClassListProps<K> & { onOpen: (c: ResultClassRef) => void }) => {
  const [filters, setFilters] = useState({ term: '', faculty: ALL, semester: ALL });
  const [page, setPage] = useState(0);
  const faculties = useQuery<Faculty[]>({ queryKey: ['faculties'], queryFn: () => api.faculties.getAll(), enabled: showFaculties });
  const query = useQuery({
    queryKey: [counted, 'classes', filters, page],
    queryFn: () =>
      load({
        term_id: filters.term || undefined,
        faculty_id: filters.faculty === ALL ? undefined : filters.faculty,
        semester: filters.semester === ALL ? undefined : filters.semester,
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
  const filtered = filters.faculty !== ALL || filters.semester !== ALL;
  return (
    <div className="space-y-4">
      <Card className="grid gap-4 p-4 sm:grid-cols-2 lg:grid-cols-3">
        <div className="space-y-1.5">
          <Label htmlFor="classes-term">Term</Label>
          <SelectField
            id="classes-term"
            value={filters.term || data?.term_id}
            onChange={set('term')}
            options={(data?.terms ?? []).map((t) => ({ value: t.id, label: t.name }))}
          />
        </div>
        {showFaculties && (
          <div className="space-y-1.5">
            <Label htmlFor="classes-faculty">Faculty</Label>
            <SelectField
              id="classes-faculty"
              value={filters.faculty}
              onChange={set('faculty')}
              options={[{ value: ALL, label: 'All faculties' }, ...(faculties.data ?? []).map((f) => ({ value: f.id, label: f.name }))]}
            />
          </div>
        )}
        <div className="space-y-1.5">
          <Label htmlFor="classes-semester">Semester</Label>
          <SelectField
            id="classes-semester"
            value={filters.semester}
            onChange={set('semester')}
            options={[{ value: ALL, label: 'All semesters' }, ...Array.from({ length: 8 }, (_, i) => ({ value: i + 1, label: `Semester ${i + 1}` }))]}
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
                {showFaculties && <TableHead>Teacher</TableHead>}
                <TableHead className="text-right">{countLabel}</TableHead>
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
                  {showFaculties && <TableCell>{c.teachers.join(', ') || '—'}</TableCell>}
                  <TableCell className="text-right tabular-nums">{c[counted]}</TableCell>
                  <TableCell className="text-right">
                    <Button
                      variant="outline" size="sm" onClick={() => onOpen(c)}
                      aria-label={`Open ${c.subject_name}, ${c.faculty_name} semester ${c.semester}`}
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
            <Button variant="outline" size="sm" disabled={(page + 1) * PAGE >= data.total} onClick={() => setPage(page + 1)}>Next</Button>
          </div>
        </div>
      )}
    </div>
  );
};

interface ClassPickerProps<K extends string> extends ClassListProps<K> {
  title: string;
  description: string;
  children: (target: ResultClassRef, onBack: () => void) => React.ReactNode;
}

/** The classes of a term, or what `children` shows for the class in the address (`?class=`), so Back and reload work. */
const ClassPicker = <K extends string>({ title, description, children, ...list }: ClassPickerProps<K>) => {
  const [params, setParams] = useSearchParams();
  const open = textToRef(params.get('class'));
  if (open) return <React.Fragment key={refToText(open)}>{children(open, () => setParams({}))}</React.Fragment>;
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-page-title text-text-primary">{title}</h1>
        <p className="text-body text-text-muted">{description}</p>
      </div>
      <ClassList {...list} onOpen={(c) => setParams({ class: refToText(c) })} />
    </div>
  );
};

export default ClassPicker;
