import React from 'react';
import { useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { PrintFacts, PrintPage, PrintSheet } from '@/components/PrintPage';
import { api } from '@/integrations/api/client';

const day = (iso: string | null) =>
  iso ? new Date(`${iso}T00:00:00`).toLocaleDateString('en-US', { month: 'long', day: 'numeric', year: 'numeric' }) : '—';

/** Printable transcript: a student's own, or (for admins) that of `:studentId`. */
const TranscriptPage: React.FC = () => {
  const { studentId } = useParams();
  const query = useQuery({
    queryKey: ['results', 'student', studentId ?? 'me'],
    queryFn: () => (studentId ? api.results.getForStudent(studentId) : api.results.getMine()),
  });
  const record = query.data;

  return (
    <PrintPage back={studentId ? '/app/students' : '/student/results'} query={query}>
      {record && (
        <PrintSheet>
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
          <PrintFacts
            items={[
              ['Name', record.student.name],
              ['Student ID', record.student.student_number],
              ['Faculty', record.student.faculty_name ?? '—'],
              ['Semester', String(record.student.semester)],
              ['Enrolled', day(record.student.enrolled_on)],
              ['Graduated', record.student.graduated_on ? day(record.student.graduated_on) : 'Not yet'],
            ]}
          />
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
        </PrintSheet>
      )}
    </PrintPage>
  );
};

export default TranscriptPage;
