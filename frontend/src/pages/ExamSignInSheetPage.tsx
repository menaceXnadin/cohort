import React from 'react';
import { useLocation, useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { PrintFacts, PrintPage, PrintSheet } from '@/components/PrintPage';
import { examDay, examHours } from '@/components/exams/format';
import { api } from '@/integrations/api/client';

/** Staff: the students of each room by seat, with a place to sign. */
const ExamSignInSheetPage: React.FC = () => {
  const { examId = '' } = useParams();
  const home = useLocation().pathname.startsWith('/teacher') ? '/teacher/exams' : '/app/exams';
  const query = useQuery({ queryKey: ['exams', 'one', Number(examId)], queryFn: () => api.exams.get(examId) });
  const exam = query.data;
  return (
    <PrintPage back={`${home}?exam=${examId}`} query={query}>
      {exam?.rooms.map((room) => {
        const students = exam.students
          .filter((s) => s.room_id === room.room_id)
          .sort((a, b) => (a.seat_no ?? 0) - (b.seat_no ?? 0));
        return (
          <PrintSheet key={room.room_id}>
            <header className="border-b border-border-default pb-4">
              <h1 className="text-page-title">{room.name}: exam sign-in sheet</h1>
              <p className="text-body text-text-muted">
                {exam.subject_name} ({exam.subject_code}) · {exam.faculty_name}, semester {exam.semester}
              </p>
            </header>
            <PrintFacts
              items={[
                ['Date', examDay(exam.exam_date)],
                ['Time', examHours(exam)],
                ['Invigilator', room.invigilator_name ?? '—'],
              ]}
            />
            <table className="w-full text-body">
              <thead>
                <tr className="border-b border-border-default text-left text-caption text-text-muted">
                  <th className="w-14 py-1 pr-3 font-semibold">Seat</th>
                  <th className="py-1 pr-3 font-semibold">Student ID</th>
                  <th className="py-1 pr-3 font-semibold">Name</th>
                  <th className="w-2/5 py-1 font-semibold">Signature</th>
                </tr>
              </thead>
              <tbody>
                {students.map((s) => (
                  <tr key={s.student_id} className="break-inside-avoid border-b border-border-subtle">
                    <td className="py-2.5 pr-3 tabular-nums">{s.seat_no}</td>
                    <td className="py-2.5 pr-3">{s.student_number}</td>
                    <td className="py-2.5 pr-3">{s.name}{s.retake && ' (retake)'}</td>
                    <td className="py-2.5 text-body-strong">{!s.allowed && 'May not sit'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {students.length === 0 && <p className="text-body text-text-muted">Nobody has a seat in this room.</p>}
          </PrintSheet>
        );
      })}
    </PrintPage>
  );
};

export default ExamSignInSheetPage;
