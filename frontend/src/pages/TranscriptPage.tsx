import React, { useEffect } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { ArrowLeft16Regular, Print16Regular } from '@fluentui/react-icons';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { ErrorState } from '@/components/feedback/ErrorState';
import { api } from '@/integrations/api/client';

const day = (iso: string | null) =>
  iso ? new Date(`${iso}T00:00:00`).toLocaleDateString('en-US', { month: 'long', day: 'numeric', year: 'numeric' }) : '—';

/** Print with the light colours, whatever theme is on screen. */
const usePrintInLight = () =>
  useEffect(() => {
    const root = document.documentElement;
    let dark = false;
    const before = () => {
      if (!root.classList.contains('dark')) return;
      dark = true;
      root.classList.remove('dark');
    };
    const after = () => {
      if (dark) root.classList.add('dark');
      dark = false;
    };
    window.addEventListener('beforeprint', before);
    window.addEventListener('afterprint', after);
    return () => {
      window.removeEventListener('beforeprint', before);
      window.removeEventListener('afterprint', after);
    };
  }, []);

/** Printable transcript: a student's own, or (for admins) that of `:studentId`. */
const TranscriptPage: React.FC = () => {
  const { studentId } = useParams();
  const navigate = useNavigate();
  usePrintInLight();
  const query = useQuery({
    queryKey: ['results', 'student', studentId ?? 'me'],
    queryFn: () => (studentId ? api.results.getForStudent(studentId) : api.results.getMine()),
  });
  const record = query.data;

  return (
    <div className="min-h-screen bg-surface-canvas px-4 py-6 print:bg-surface-default print:p-0">
      <div className="mx-auto max-w-4xl space-y-4">
        <div className="flex justify-between gap-3 print:hidden">
          <Button variant="ghost" onClick={() => navigate(studentId ? '/app/students' : '/student/results')}>
            <ArrowLeft16Regular aria-hidden /> Back
          </Button>
          <Button disabled={!record} onClick={() => window.print()}>
            <Print16Regular aria-hidden /> Print or save as PDF
          </Button>
        </div>
        {query.isError ? (
          <ErrorState title="Couldn't load the transcript" message={query.error.message} onRetry={() => void query.refetch()} />
        ) : !record ? (
          <Skeleton className="h-96 w-full" />
        ) : (
          <article className="space-y-6 rounded-lg border border-border-subtle bg-surface-default p-8 text-text-primary print:border-0 print:p-0">
            <header className="flex flex-wrap items-start justify-between gap-4 border-b border-border-default pb-4">
              <div>
                <h1 className="text-page-title">Academic transcript</h1>
                <p className="text-body text-text-muted">{studentId ? 'Issued' : 'Unofficial copy, printed'} on {day(record.issued_on)}</p>
              </div>
              <div className="text-right">
                <p className="text-page-title tabular-nums">CGPA {record.cgpa === null ? '—' : record.cgpa.toFixed(2)}</p>
                <p className="text-body text-text-muted">Credits earned: {record.credits_earned} of {record.credits}</p>
              </div>
            </header>
            <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
              {[
                ['Name', record.student.name],
                ['Student ID', record.student.student_number],
                ['Faculty', record.student.faculty_name ?? '—'],
                ['Semester', String(record.student.semester)],
                ['Enrolled', day(record.student.enrolled_on)],
                ['Graduated', record.student.graduated_on ? day(record.student.graduated_on) : 'Not yet'],
              ].map(([label, value]) => (
                <div key={label}>
                  <dt className="text-caption text-text-muted">{label}</dt>
                  <dd className="text-body-strong">{value}</dd>
                </div>
              ))}
            </dl>
            {record.terms.length === 0 && <p className="text-body text-text-muted">No results have been published yet.</p>}
            {[...record.terms].reverse().map((term) => (
              <section key={`${term.term_id}-${term.faculty_name}-${term.semester}`} className="break-inside-avoid space-y-2">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <h2 className="text-subheading">{term.term_name} · {term.faculty_name}, semester {term.semester}</h2>
                  <p className="text-body-strong tabular-nums">
                    GPA {term.gpa === null ? '—' : term.gpa.toFixed(2)}
                    {term.unpublished_subjects > 0 && ' (provisional)'}
                  </p>
                </div>
                <table className="w-full text-body">
                  <thead>
                    <tr className="border-b border-border-default text-left text-caption text-text-muted">
                      <th className="py-1 pr-3 font-semibold">Code</th>
                      <th className="py-1 pr-3 font-semibold">Subject</th>
                      <th className="py-1 pr-3 text-right font-semibold">Credits</th>
                      <th className="py-1 pr-3 text-right font-semibold">Total</th>
                      <th className="py-1 pr-3 font-semibold">Grade</th>
                      <th className="py-1 text-right font-semibold">Points</th>
                    </tr>
                  </thead>
                  <tbody>
                    {term.subjects.map((s) => (
                      <tr key={s.subject_id} className="border-b border-border-subtle">
                        <td className="py-1.5 pr-3">{s.subject_code}</td>
                        <td className="py-1.5 pr-3">{s.subject_name}{s.retake && ' (retake)'}{!s.counted && ' *'}</td>
                        <td className="py-1.5 pr-3 text-right tabular-nums">{s.credits}</td>
                        <td className="py-1.5 pr-3 text-right tabular-nums">{s.percentage}%</td>
                        <td className="py-1.5 pr-3">{s.letter}</td>
                        <td className="py-1.5 text-right tabular-nums">{s.grade_points.toFixed(2)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </section>
            ))}
            <footer className="text-caption text-text-muted">
              GPA is the average of the grade points, weighted by credits. The CGPA uses the best attempt at each subject.
              {record.terms.some((t) => t.subjects.some((s) => !s.counted)) && ' * Not in the CGPA, because another attempt counts.'}
            </footer>
          </article>
        )}
      </div>
    </div>
  );
};

export default TranscriptPage;
