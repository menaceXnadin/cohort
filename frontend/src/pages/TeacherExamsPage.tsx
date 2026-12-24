import React from 'react';
import { useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import TeacherSidebar from '@/components/TeacherSidebar';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import ExamView from '@/components/exams/ExamView';
import { examDay, examHours } from '@/components/exams/format';
import { api } from '@/integrations/api/client';

const ExamList: React.FC<{ onOpen: (id: number) => void }> = ({ onOpen }) => {
  const query = useQuery({ queryKey: ['exams', 'teaching'], queryFn: () => api.exams.getTeaching() });
  if (query.isError) {
    return <ErrorState title="Couldn't load the exams" message={query.error.message} onRetry={() => void query.refetch()} />;
  }
  if (!query.data) return <Skeleton className="h-64 w-full" />;
  if (query.data.length === 0) {
    return <EmptyState title="No exams yet" description="Exams of your classes, and exams you invigilate, appear here once they are published." />;
  }
  return (
    <Card className="overflow-x-auto">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>When</TableHead>
            <TableHead>Subject</TableHead>
            <TableHead>Class</TableHead>
            <TableHead>Your part</TableHead>
            <TableHead><span className="sr-only">Open</span></TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {query.data.map((e) => (
            <TableRow key={e.id}>
              <TableCell className="tabular-nums">
                <p className="text-body-strong text-text-primary">{examDay(e.exam_date)}</p>
                <p className="text-caption text-text-muted">{examHours(e)}</p>
              </TableCell>
              <TableCell>
                <p>{e.subject_name}</p>
                <p className="text-caption text-text-muted">{e.subject_code}</p>
              </TableCell>
              <TableCell>{e.faculty_name}, semester {e.semester}</TableCell>
              <TableCell>
                {[e.teaches && 'Your class', e.watches_room && `Invigilate in ${e.watches_room}`].filter(Boolean).join(' · ')}
              </TableCell>
              <TableCell className="text-right">
                <Button variant="outline" size="sm" aria-label={`Open the exam in ${e.subject_name}`} onClick={() => onOpen(e.id)}>
                  Open
                </Button>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </Card>
  );
};

/** Teacher: exams of their classes and those they invigilate. */
const TeacherExamsPage: React.FC = () => {
  const [params, setParams] = useSearchParams();
  const examId = Number(params.get('exam'));
  return (
    <TeacherSidebar>
      <div className="mx-auto max-w-7xl space-y-4">
        {examId > 0 ? (
          <ExamView key={examId} examId={examId} onBack={() => setParams({})} printPath={`/teacher/exams/${examId}/sign-in`} />
        ) : (
          <>
            <div>
              <h1 className="text-page-title text-text-primary">Exams</h1>
              <p className="text-body text-text-muted">Exams of your classes and the ones you invigilate.</p>
            </div>
            <ExamList onOpen={(id) => setParams({ exam: String(id) })} />
          </>
        )}
      </div>
    </TeacherSidebar>
  );
};

export default TeacherExamsPage;
