import React, { useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { SelectField } from '@/components/fluent/fields';
import Pager from '@/components/leave/Pager';
import { api } from '@/integrations/api/client';
import type { Faculty } from '@/integrations/api/types';
import { countStudents, money } from './format';

const PAGE = 50;
const ALL = 'all';
const START = { status: 'owing', faculty: ALL, semester: ALL, search: '' };

/** Who owes what. Opens one student's account. */
const StudentAccounts: React.FC<{ onOpen: (studentId: number) => void }> = ({ onOpen }) => {
  const [filters, setFilters] = useState(START);
  const [page, setPage] = useState(0);
  const faculties = useQuery<Faculty[]>({ queryKey: ['faculties'], queryFn: () => api.faculties.getAll() });
  const search = filters.search.trim();
  // Someone who types a name wants that student, whatever they owe
  const status = search && filters.status === START.status ? ALL : filters.status;
  const query = useQuery({
    queryKey: ['fees', 'students', { ...filters, search, status }, page],
    queryFn: () =>
      api.fees.getStudents({
        status: status === ALL ? undefined : status,
        faculty_id: filters.faculty === ALL ? undefined : filters.faculty,
        semester: filters.semester === ALL ? undefined : filters.semester,
        search: search || undefined,
        skip: page * PAGE,
        limit: PAGE,
      }),
    placeholderData: keepPreviousData,
  });
  const set = (name: keyof typeof filters) => (value: string) => {
    setFilters((f) => ({ ...f, [name]: value }));
    setPage(0);
  };
  const data = query.data;
  return (
    <div className="space-y-4">
      <Card className="grid gap-4 p-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="space-y-1.5">
          <Label htmlFor="accounts-search">Name or ID</Label>
          <Input id="accounts-search" value={filters.search} maxLength={100} onChange={(e) => set('search')(e.target.value)} />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="accounts-status">Show</Label>
          <SelectField
            id="accounts-status" value={status} onChange={set('status')}
            options={[
              { value: 'owing', label: 'Owes something' }, { value: 'overdue', label: 'Overdue' },
              { value: 'credit', label: 'Has credit' }, { value: ALL, label: 'All students' },
            ]}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="accounts-faculty">Faculty</Label>
          <SelectField
            id="accounts-faculty" value={filters.faculty} onChange={set('faculty')}
            options={[{ value: ALL, label: 'All faculties' }, ...(faculties.data ?? []).map((f) => ({ value: f.id, label: f.name }))]}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="accounts-semester">Semester</Label>
          <SelectField
            id="accounts-semester" value={filters.semester} onChange={set('semester')}
            options={[{ value: ALL, label: 'All semesters' }, ...Array.from({ length: 8 }, (_, i) => ({ value: i + 1, label: `Semester ${i + 1}` }))]}
          />
        </div>
      </Card>
      {query.isError ? (
        <ErrorState title="Couldn't load the accounts" message={query.error.message} onRetry={() => void query.refetch()} />
      ) : !data ? (
        <Skeleton className="h-64 w-full" />
      ) : data.students.length === 0 ? (
        <EmptyState
          isFiltered={status !== 'owing' || filters.faculty !== ALL || filters.semester !== ALL}
          title={status === 'owing' ? 'Nobody owes anything' : 'No students match'}
          description={status === 'owing' ? 'Students appear here once you charge their class.' : 'Try other filters.'}
        />
      ) : (
        <>
          <p className="text-body tabular-nums text-text-secondary">
            {countStudents(data.total)}, owing {money(data.owed)} in total
            {data.overdue > 0 && <>, of which <span className="font-semibold text-status-error">{money(data.overdue)}</span> is overdue</>}.
          </p>
          <Card className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Student</TableHead>
                  <TableHead>Class</TableHead>
                  <TableHead className="text-right">Overdue</TableHead>
                  <TableHead className="text-right">Owes</TableHead>
                  <TableHead><span className="sr-only">Open</span></TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.students.map((s) => (
                  <TableRow key={s.id}>
                    <TableCell>
                      <div className="flex flex-wrap items-center gap-2 text-body-strong text-text-primary">
                        {s.name} {!s.is_studying && <Badge variant="secondary">Left</Badge>}
                      </div>
                      <p className="text-caption text-text-muted">{s.student_number}</p>
                    </TableCell>
                    <TableCell>{s.faculty_name ?? '—'}, semester {s.semester}</TableCell>
                    <TableCell className="whitespace-nowrap text-right tabular-nums">
                      {s.overdue > 0 ? <span className="text-status-error">{money(s.overdue)}</span> : '—'}
                    </TableCell>
                    <TableCell className="whitespace-nowrap text-right tabular-nums">
                      {s.balance < 0 ? `${money(-s.balance)} credit` : s.balance > 0 ? money(s.balance) : '—'}
                    </TableCell>
                    <TableCell className="text-right">
                      <Button size="sm" variant="outline" aria-label={`Open the account of ${s.name}`} onClick={() => onOpen(s.id)}>Open</Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </Card>
          <Pager page={page} size={PAGE} total={data.total} onChange={setPage} />
        </>
      )}
    </div>
  );
};

export default StudentAccounts;
