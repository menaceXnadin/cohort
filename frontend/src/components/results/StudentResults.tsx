import React from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { DocumentText16Regular } from '@fluentui/react-icons';
import { Badge } from '@/components/ui/badge';
import { buttonVariants } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { api, type StudentRecord, type TermResults } from '@/integrations/api/client';

const TermCard: React.FC<{ term: TermResults }> = ({ term }) => (
  <Card className="overflow-hidden">
    <div className="flex flex-wrap items-start justify-between gap-3 border-b border-border-subtle px-5 py-4">
      <div>
        <h2 className="text-subheading text-text-primary">{term.term_name}</h2>
        <p className="text-caption text-text-muted">{term.faculty_name}, semester {term.semester}</p>
      </div>
      <div className="text-right">
        <p className="text-subheading tabular-nums text-text-primary">GPA {term.gpa === null ? '—' : term.gpa.toFixed(2)}</p>
        <p className="text-caption text-text-muted">Credits earned: {term.credits_earned} of {term.credits}</p>
      </div>
    </div>
    {term.unpublished_subjects > 0 && (
      <p className="border-b border-border-subtle bg-surface-subtle px-5 py-2 text-body text-text-secondary">
        Subjects still to be published: {term.unpublished_subjects}. The GPA will change.
      </p>
    )}
    <div className="overflow-x-auto">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Subject</TableHead>
            <TableHead className="text-right">Credits</TableHead>
            <TableHead className="text-right">Internal</TableHead>
            <TableHead className="text-right">Final</TableHead>
            <TableHead className="text-right">Total</TableHead>
            <TableHead>Grade</TableHead>
            <TableHead className="text-right">Points</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {term.subjects.map((s) => (
            <TableRow key={s.subject_id}>
              <TableCell>
                <p className="text-body-strong text-text-primary">{s.subject_name}</p>
                <p className="text-caption text-text-muted">
                  {s.subject_code}
                  {s.retake && ' · Retake'}
                  {!s.counted && ' · Not in the overall GPA (better result in another attempt)'}
                </p>
              </TableCell>
              <TableCell className="text-right tabular-nums">{s.credits}</TableCell>
              <TableCell className="text-right tabular-nums">{s.internal_marks} / {s.internal_max}</TableCell>
              <TableCell className="text-right tabular-nums">
                {s.final_absent ? 'Absent' : `${s.final_marks} / ${s.final_max}`}
              </TableCell>
              <TableCell className="text-right tabular-nums">{s.percentage}%</TableCell>
              <TableCell><Badge variant={s.passed ? 'secondary' : 'destructive'}>{s.letter}</Badge></TableCell>
              <TableCell className="text-right tabular-nums">{s.grade_points.toFixed(2)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  </Card>
);

/** Published results per term: the signed-in student's own, or (for admins) those of `studentId`. */
const StudentResults: React.FC<{ studentId?: string }> = ({ studentId }) => {
  const query = useQuery({
    queryKey: ['results', 'student', studentId ?? 'me'],
    queryFn: () => (studentId ? api.results.getForStudent(studentId) : api.results.getMine()),
  });
  if (query.isError) {
    return <ErrorState title="Couldn't load the results" message={query.error.message} onRetry={() => void query.refetch()} />;
  }
  if (!query.data) return <Skeleton className="h-40 w-full" />;
  return <ResultsView record={query.data} transcript={studentId ? `/app/students/${studentId}/transcript` : '/student/transcript'} />;
};

/** `transcript`: address of the page to print, if there is one. */
export const ResultsView: React.FC<{ record: StudentRecord; transcript?: string }> = ({ record, transcript }) => {
  if (record.terms.length === 0) {
    return <EmptyState title="No results yet" description="Results appear here once they are published." />;
  }
  return (
    <div className="space-y-4">
      <Card className="flex flex-wrap items-center justify-between gap-4 px-5 py-4">
        <dl className="flex flex-wrap gap-x-8 gap-y-2">
          {[
            ['Overall GPA (CGPA)', record.cgpa === null ? '—' : record.cgpa.toFixed(2)],
            ['Credits earned', `${record.credits_earned} of ${record.credits}`],
            ['Subjects still to pass', String(record.subjects_to_pass)],
          ].map(([label, value]) => (
            <div key={label}>
              <dt className="text-caption text-text-muted">{label}</dt>
              <dd className="text-subheading tabular-nums text-text-primary">{value}</dd>
            </div>
          ))}
        </dl>
        {transcript && (
          <Link to={transcript} className={buttonVariants({ variant: 'outline' })}>
            <DocumentText16Regular aria-hidden /> Transcript
          </Link>
        )}
      </Card>
      {record.retakes.map((r) => (
        <p key={r.id} className="rounded-md bg-surface-subtle px-5 py-2 text-body text-text-secondary">
          Retaking {r.subject_name} in {r.term_name}, with {r.faculty_name} semester {r.semester}.
        </p>
      ))}
      {record.terms.map((t) => <TermCard key={`${t.term_id}-${t.faculty_name}-${t.semester}`} term={t} />)}
    </div>
  );
};

export default StudentResults;
