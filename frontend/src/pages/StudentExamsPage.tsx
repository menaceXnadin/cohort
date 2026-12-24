import React from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Print16Regular } from '@fluentui/react-icons';
import StudentSidebar from '@/components/StudentSidebar';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { examDay, examHours, standingText } from '@/components/exams/format';
import { api } from '@/integrations/api/client';

const StudentExamsPage: React.FC = () => {
  const navigate = useNavigate();
  const query = useQuery({ queryKey: ['exams', 'me'], queryFn: () => api.exams.getMine() });
  const data = query.data;
  return (
    <StudentSidebar>
      <div className="mx-auto w-full max-w-5xl space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h1 className="text-page-title text-text-primary">My Exams</h1>
          {data && data.exams.some((e) => e.allowed) && (
            <Button variant="outline" onClick={() => navigate('/student/exams/admit-card')}>
              <Print16Regular aria-hidden /> Admit card
            </Button>
          )}
        </div>
        {query.isError ? (
          <ErrorState title="Couldn't load your exams" message={query.error.message} onRetry={() => void query.refetch()} />
        ) : !data ? (
          <Skeleton className="h-64 w-full" />
        ) : data.exams.length === 0 ? (
          <EmptyState title="No exams yet" description="Your exams appear here once the timetable is published." />
        ) : (
          <ul className="space-y-3">
            {data.exams.map((e) => (
              <li key={e.id}>
                <Card className="grid gap-4 p-4 sm:grid-cols-[1.2fr_2fr_1.2fr_1.6fr]">
                  <div>
                    <p className="text-body-strong text-text-primary">{examDay(e.exam_date)}</p>
                    <p className="text-body tabular-nums text-text-secondary">{examHours(e)}</p>
                  </div>
                  <div>
                    <p className="text-body-strong text-text-primary">
                      {e.subject_name} {e.retake && <Badge variant="secondary">Retake</Badge>}
                    </p>
                    <p className="text-caption text-text-muted">{e.subject_code}</p>
                  </div>
                  <div>
                    <p className="text-body-strong text-text-primary">{e.room ?? 'Room not set yet'}</p>
                    {e.seat_no !== null && <p className="text-body text-text-secondary">Seat {e.seat_no}</p>}
                  </div>
                  <div>
                    <Badge variant={e.allowed ? 'success' : 'destructive'}>{e.allowed ? 'You may sit' : "You can't sit this exam"}</Badge>
                    <p className="mt-1 text-caption text-text-muted">{standingText(e, data.minimum_percentage)}</p>
                  </div>
                </Card>
              </li>
            ))}
          </ul>
        )}
      </div>
    </StudentSidebar>
  );
};

export default StudentExamsPage;
