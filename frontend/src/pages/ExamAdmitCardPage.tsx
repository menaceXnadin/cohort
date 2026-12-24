import React from 'react';
import { useQuery } from '@tanstack/react-query';
import { PrintFacts, PrintPage, PrintSheet } from '@/components/PrintPage';
import { examDay, examHours } from '@/components/exams/format';
import { api } from '@/integrations/api/client';

/** Student: the exams they may sit, to print and bring along. */
const ExamAdmitCardPage: React.FC = () => {
  const query = useQuery({ queryKey: ['exams', 'me'], queryFn: () => api.exams.getMine() });
  const data = query.data;
  const exams = (data?.exams ?? []).filter((e) => e.allowed);
  return (
    <PrintPage back="/student/exams" query={query}>
      {data && (
        <PrintSheet>
          <header className="border-b border-border-default pb-4">
            <h1 className="text-page-title">Exam admit card</h1>
            <p className="text-body text-text-muted">{[...new Set(exams.map((e) => e.term_name))].join(', ')}</p>
          </header>
          <PrintFacts
            items={[
              ['Name', data.student.name],
              ['Student ID', data.student.student_number],
              ['Class', `${data.student.faculty_name ?? '—'}, semester ${data.student.semester}`],
            ]}
          />
          {exams.length === 0 ? (
            <p className="text-body text-text-muted">There are no exams you can sit.</p>
          ) : (
            <table className="w-full text-body">
              <thead>
                <tr className="border-b border-border-default text-left text-caption text-text-muted">
                  <th className="py-1 pr-3 font-semibold">Date</th>
                  <th className="py-1 pr-3 font-semibold">Time</th>
                  <th className="py-1 pr-3 font-semibold">Subject</th>
                  <th className="py-1 pr-3 font-semibold">Room</th>
                  <th className="py-1 font-semibold">Seat</th>
                </tr>
              </thead>
              <tbody>
                {exams.map((e) => (
                  <tr key={e.id} className="border-b border-border-subtle">
                    <td className="py-1.5 pr-3">{examDay(e.exam_date)}</td>
                    <td className="py-1.5 pr-3 tabular-nums">{examHours(e)}</td>
                    <td className="py-1.5 pr-3">{e.subject_name} ({e.subject_code}){e.retake && ', retake'}</td>
                    <td className="py-1.5 pr-3">{e.room ?? 'Not set yet'}</td>
                    <td className="py-1.5 tabular-nums">{e.seat_no ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <footer className="text-caption text-text-muted">
            Bring this card and your student ID. Rooms and times can still change, so check the Exams page before you come.
          </footer>
        </PrintSheet>
      )}
    </PrintPage>
  );
};

export default ExamAdmitCardPage;
