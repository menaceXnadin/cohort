import React from 'react';
import { useSearchParams } from 'react-router-dom';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import ExamRoomsPanel from '@/components/exams/ExamRoomsPanel';
import ExamTimetable from '@/components/exams/ExamTimetable';
import ExamView from '@/components/exams/ExamView';

/** Admin: schedule and publish exams, choose rooms, decide who may sit. The open exam is in the address (`?exam=`). */
const ExamsPage: React.FC = () => {
  const [params, setParams] = useSearchParams();
  const examId = Number(params.get('exam'));
  if (examId > 0) return <ExamView key={examId} examId={examId} onBack={() => setParams({})} printPath={`/app/exams/${examId}/sign-in`} />;
  return (
    <Tabs value={params.get('tab') === 'rooms' ? 'rooms' : 'timetable'} onValueChange={(tab) => setParams(tab === 'rooms' ? { tab } : {})}>
      <div className="mb-4 space-y-4">
        <div>
          <h1 className="text-page-title text-text-primary">Exams</h1>
          <p className="text-body text-text-muted">Students and teachers see an exam after you publish it.</p>
        </div>
        <TabsList>
          <TabsTrigger value="timetable">Timetable</TabsTrigger>
          <TabsTrigger value="rooms">Rooms</TabsTrigger>
        </TabsList>
      </div>
      <TabsContent value="timetable" className="mt-0">
        <ExamTimetable onOpen={(id) => setParams({ exam: String(id) })} />
      </TabsContent>
      <TabsContent value="rooms" className="mt-0">
        <ExamRoomsPanel />
      </TabsContent>
    </Tabs>
  );
};

export default ExamsPage;
