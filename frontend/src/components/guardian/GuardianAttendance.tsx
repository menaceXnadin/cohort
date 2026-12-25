import React, { useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { describeEligibility, formatPercent, toneClasses } from '@/components/attendance-admin/metrics';
import { RecordStatusBadge, formatDateLabel } from '@/components/attendance-admin/shared';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { SelectField } from '@/components/fluent/fields';
import Pager from '@/components/leave/Pager';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { api } from '@/integrations/api/client';
import { cn } from '@/lib/utils';

const PAGE = 20;
const STATUSES = [
  { value: '', label: 'All classes' },
  { value: 'absent', label: 'Absent' },
  { value: 'late', label: 'Late' },
  { value: 'excused', label: 'Excused' },
  { value: 'present', label: 'Present' },
];

const ClassHistory: React.FC<{ studentId: number }> = ({ studentId }) => {
  const [status, setStatus] = useState('');
  const [page, setPage] = useState(0);
  const query = useQuery({
    queryKey: ['guardian', studentId, 'records', status, page],
    queryFn: () => api.guardian.getRecords(studentId, { status: status || undefined, skip: page * PAGE, limit: PAGE }),
    placeholderData: keepPreviousData,
  });
  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-section-title text-text-primary">Class by class</h2>
        <SelectField
          aria-label="Show" className="max-w-48" value={status} options={STATUSES}
          onChange={(value) => {
            setStatus(value);
            setPage(0);
          }}
        />
      </div>
      {query.isError ? (
        <ErrorState title="Couldn't load the classes" message={query.error.message} onRetry={() => void query.refetch()} />
      ) : !query.data ? (
        <Skeleton className="h-40 w-full" />
      ) : query.data.total === 0 ? (
        <EmptyState title={status ? 'No such classes' : 'No classes recorded yet'} isFiltered={!!status} />
      ) : (
        <>
          <Card className="overflow-hidden">
            <ul className="divide-y divide-border-subtle">
              {query.data.records.map((r) => (
                <li key={r.id} className="flex items-center justify-between gap-4 px-5 py-3">
                  <div className="min-w-0">
                    <p className="break-words text-body-strong text-text-primary">{r.subject_name}</p>
                    <p className="text-caption text-text-muted">{formatDateLabel(r.date)}, {r.start_time}–{r.end_time}</p>
                  </div>
                  <RecordStatusBadge status={r.status} />
                </li>
              ))}
            </ul>
          </Card>
          <Pager page={page} size={PAGE} total={query.data.total} onChange={setPage} />
        </>
      )}
    </section>
  );
};

const GuardianAttendance: React.FC<{ studentId: number }> = ({ studentId }) => {
  const query = useQuery({ queryKey: ['guardian', studentId, 'attendance'], queryFn: () => api.guardian.getAttendance(studentId) });
  if (query.isError) {
    return <ErrorState title="Couldn't load the attendance" message={query.error.message} onRetry={() => void query.refetch()} />;
  }
  if (!query.data) return <Skeleton className="h-64 w-full" />;
  const { overall, per_subject: subjects, term, eligibility } = query.data;
  const exams = describeEligibility(overall);
  return (
    <div className="space-y-6">
      <section className="space-y-3">
        <h2 className="text-section-title text-text-primary">{term ? term.name : 'No term yet'}</h2>
        <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {[
            { label: 'Attendance', value: formatPercent(overall.percentage), note: `At least ${eligibility.minimum_percentage}% is needed` },
            { label: 'Attended', value: String(overall.attended), note: `Of ${overall.considered} classes held` },
            { label: 'Absent', value: String(overall.absent), note: overall.excused > 0 ? `And ${overall.excused} excused` : undefined },
            { label: 'Permission to sit exams', value: exams?.label ?? '—', tone: exams?.tone },
          ].map(({ label, value, note, tone }) => (
            <Card key={label} className="p-4">
              <dt className="text-caption text-text-muted">{label}</dt>
              <dd className={cn('text-section-title tabular-nums', tone ? toneClasses[tone].text : 'text-text-primary')}>{value}</dd>
              {note && <dd className="text-caption text-text-muted">{note}</dd>}
            </Card>
          ))}
        </dl>
        {subjects.length > 0 && (
          <Card className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Subject</TableHead>
                  <TableHead className="text-right">Attended</TableHead>
                  <TableHead className="text-right">Absent</TableHead>
                  <TableHead className="text-right">Attendance</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {subjects.map((s) => (
                  <TableRow key={s.subject_id}>
                    <TableCell className="text-body-strong text-text-primary">{s.subject_name ?? s.subject_code}</TableCell>
                    <TableCell className="whitespace-nowrap text-right tabular-nums">{s.attended} of {s.considered}</TableCell>
                    <TableCell className="text-right tabular-nums">{s.absent}</TableCell>
                    <TableCell className={cn('text-right tabular-nums', s.eligible === false && 'text-status-error')}>{formatPercent(s.percentage)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </Card>
        )}
      </section>
      <ClassHistory studentId={studentId} />
    </div>
  );
};

export default GuardianAttendance;
