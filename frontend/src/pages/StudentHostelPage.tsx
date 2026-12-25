import React from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import StudentSidebar from '@/components/StudentSidebar';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { day, money } from '@/components/hostel/format';
import { api } from '@/integrations/api/client';

const StudentHostelPage: React.FC = () => {
  const query = useQuery({ queryKey: ['hostel', 'me'], queryFn: () => api.hostel.getMine() });
  const place = query.data?.place;
  const facts = place ? [
    [place.has_begun ? 'Since' : 'From', day(place.moved_in)], ['Floor', place.floor], ['Address', place.address],
    ['Warden', place.warden_name], ["Warden's phone", place.warden_phone],
    ['Fee a month', place.monthly_fee ? money(place.monthly_fee) : null],
  ].filter(([, value]) => value) : [];
  return (
    <StudentSidebar>
      <div className="mx-auto w-full max-w-5xl space-y-4">
        <div>
          <h1 className="text-page-title text-text-primary">Hostel</h1>
          <p className="text-body text-text-muted">Your room in a hostel. The hostel office gives and changes places.</p>
        </div>
        {query.isError ? (
          <ErrorState title="Couldn't load your place" message={query.error.message} onRetry={() => void query.refetch()} />
        ) : !query.data ? (
          <Skeleton className="h-48 w-full" />
        ) : (
          <>
            {place ? (
              <Card className="space-y-4 p-5">
                <h2 className="break-words text-section-title text-text-primary">{place.hostel_name}, room {place.room_number}</h2>
                <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
                  {facts.map(([label, value]) => (
                    <div key={label}>
                      <dt className="text-caption text-text-muted">{label}</dt>
                      <dd className="break-words text-body text-text-primary">{value}</dd>
                    </div>
                  ))}
                </dl>
                {place.monthly_fee && (
                  <p className="text-body text-text-muted">
                    The fees are on <Link to="/student/fees" className="text-brand underline underline-offset-2">My Fees</Link>.
                  </p>
                )}
              </Card>
            ) : (
              <EmptyState title="You don't have a place in a hostel" description="Ask the hostel office if you need one." />
            )}
            {query.data.history.length > 0 && (
              <Card className="overflow-hidden">
                <h2 className="border-b border-border-subtle px-5 py-3 text-subheading text-text-primary">Earlier</h2>
                <ul className="divide-y divide-border-subtle">
                  {query.data.history.map((s) => (
                    <li key={s.id} className="px-5 py-3">
                      <p className="break-words text-body-strong text-text-primary">{s.hostel_name}, room {s.room_number}</p>
                      <p className="text-caption text-text-muted">{day(s.moved_in)} to {day(s.moved_out!)}</p>
                    </li>
                  ))}
                </ul>
              </Card>
            )}
          </>
        )}
      </div>
    </StudentSidebar>
  );
};

export default StudentHostelPage;
