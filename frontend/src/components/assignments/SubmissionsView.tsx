import React, { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft16Regular } from '@fluentui/react-icons';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { SelectField } from '@/components/fluent/fields';
import { api, type StudentSubmission } from '@/integrations/api/client';
import FileButton from './FileButton';
import MarkDialog from './MarkDialog';
import { showMoment } from './format';

type Filter = 'all' | 'to_mark' | 'missing' | 'marked';

const needsMark = (s: StudentSubmission) => !!s.submitted_at && !s.mark;
const FILTERS: Record<Filter, { label: string; shows: (s: StudentSubmission) => boolean }> = {
  all: { label: 'Everyone', shows: () => true },
  to_mark: { label: 'To mark', shows: needsMark },
  missing: { label: 'Not handed in', shows: (s) => !s.submitted_at },
  marked: { label: 'Marked', shows: (s) => !!s.mark },
};

/** Who in the class handed in one assignment, and their marks. */
const SubmissionsView: React.FC<{ assignmentId: number; onBack: () => void }> = ({ assignmentId, onBack }) => {
  const queryClient = useQueryClient();
  const [filter, setFilter] = useState<Filter>('all');
  const [openId, setOpenId] = useState<number | null>(null);
  const query = useQuery({
    queryKey: ['assignments', 'submissions', assignmentId],
    queryFn: () => api.assignments.getSubmissions(assignmentId),
  });
  const back = (
    <Button variant="ghost" size="sm" onClick={onBack}>
      <ArrowLeft16Regular aria-hidden /> All assignments of this class
    </Button>
  );
  if (query.isError) {
    return (
      <div className="space-y-4">
        {back}
        <ErrorState title="Couldn't load the work" message={query.error.message} onRetry={() => void query.refetch()} />
      </div>
    );
  }
  const data = query.data;
  if (!data) return <Skeleton className="h-64 w-full" />;
  const { assignment: a, students } = data;
  const shown = students.filter(FILTERS[filter].shows);
  const open = students.find((s) => s.student_id === openId);
  const next = students.find((s) => needsMark(s) && s.student_id !== openId);
  return (
    <div className="space-y-4">
      {back}
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <h1 className="break-words text-page-title text-text-primary">{a.title}</h1>
          <p className="text-body text-text-muted">
            {data.subject_name} · {data.faculty_name}, semester {data.semester} · {a.is_past_due ? 'was due' : 'due'} {showMoment(a.due_at)}
          </p>
        </div>
        <SelectField
          aria-label="Show"
          className="w-full sm:w-56"
          value={filter}
          onChange={(v) => setFilter(v as Filter)}
          options={(Object.keys(FILTERS) as Filter[]).map((f) => ({
            value: f, label: `${FILTERS[f].label} (${students.filter(FILTERS[f].shows).length})`,
          }))}
        />
      </div>
      {(a.instructions || a.file_name) && (
        <Card className="space-y-3 px-5 py-4">
          {a.instructions && <p className="whitespace-pre-line break-words text-body text-text-secondary">{a.instructions}</p>}
          {a.file_name && <FileButton name={a.file_name} size={a.size_bytes ?? 0} load={() => api.assignments.downloadTask(a.id)} />}
        </Card>
      )}
      {shown.length === 0 ? (
        <EmptyState
          isFiltered={filter !== 'all'}
          title={filter === 'all' ? 'No students in this class' : `${FILTERS[filter].label}: nobody`}
          description={filter === 'all' ? 'Students appear here once they are in the class.' : 'Choose "Everyone" to see the whole class.'}
        />
      ) : (
        <Card className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Student</TableHead>
                <TableHead>Handed in</TableHead>
                <TableHead className="text-right">{a.max_marks !== null ? `Marks (of ${a.max_marks})` : 'Answer'}</TableHead>
                <TableHead><span className="sr-only">Open</span></TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {shown.map((s) => (
                <TableRow key={s.student_id}>
                  <TableCell>
                    <p className="text-body-strong text-text-primary">{s.name}</p>
                    <p className="text-caption text-text-muted">{s.student_number}</p>
                  </TableCell>
                  <TableCell>
                    {s.submitted_at ? (
                      <span className="flex flex-wrap items-center gap-2">
                        {showMoment(s.submitted_at)}
                        {s.late && <Badge variant="warning">Late</Badge>}
                        {s.files > 0 && <span className="text-caption text-text-muted">{s.files} {s.files === 1 ? 'file' : 'files'}</span>}
                      </span>
                    ) : (
                      <span className="text-text-muted">{a.is_past_due ? 'Not handed in' : 'Not yet'}</span>
                    )}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {s.mark ? (s.mark.marks ?? <Badge variant="success">Answered</Badge>) : needsMark(s) ? <Badge variant="info">To mark</Badge> : '—'}
                  </TableCell>
                  <TableCell className="text-right">
                    {(data.can_edit || s.submitted_at || s.mark) && (
                      <Button
                        variant="outline" size="sm" onClick={() => setOpenId(s.student_id)}
                        aria-label={`${needsMark(s) && data.can_edit ? 'Mark the work of' : 'Open'} ${s.name}`}
                      >
                        {needsMark(s) && data.can_edit ? 'Mark' : 'Open'}
                      </Button>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Card>
      )}
      {open && (
        <MarkDialog
          key={open.student_id}
          assignment={a}
          student={open}
          canEdit={data.can_edit && !data.visible_from}
          onNext={next && (() => setOpenId(next.student_id))}
          onClose={() => setOpenId(null)}
          onChanged={() => void queryClient.invalidateQueries({ queryKey: ['assignments'] })}
        />
      )}
    </div>
  );
};

export default SubmissionsView;
