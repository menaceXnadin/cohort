import React, { useEffect, useRef } from 'react';
import { useQuery } from '@tanstack/react-query';
import { PersonAvailable16Regular } from '@fluentui/react-icons';
import { Progress } from '@/components/ui/progress';
import { api } from '@/integrations/api/client';
import { cn } from '@/lib/utils';

const REFRESH_MS = 5_000;

export interface CheckinCountProps {
  sessionId: number;
  /** `inline` = one line beside buttons; `panel` = with a bar; `projector` = panel, readable from the back row. */
  size?: 'inline' | 'panel' | 'projector';
  /** The number changed since it was last shown, e.g. to reload the student list next to it. */
  onChange?: () => void;
  className?: string;
}

/** Live "42 of 60 checked in" for one of today's sessions (`GET /attendance/sessions/{id}/checkin-count`). */
const CheckinCount: React.FC<CheckinCountProps> = ({ sessionId, size = 'inline', onChange, className }) => {
  const { data, isError } = useQuery({
    queryKey: ['checkin-count', sessionId],
    queryFn: () => api.sessions.getCheckinCount(sessionId),
    staleTime: 0,
    refetchInterval: REFRESH_MS,
    // The projector window often isn't the one the teacher is working in.
    refetchIntervalInBackground: size !== 'inline',
    retry: 1,
  });

  const checkedIn = data?.checked_in;
  const seen = useRef<{ sessionId: number; checkedIn: number } | null>(null);
  const onChangeRef = useRef(onChange);
  useEffect(() => {
    onChangeRef.current = onChange;
  });
  useEffect(() => {
    if (checkedIn === undefined) return;
    const before = seen.current;
    seen.current = { sessionId, checkedIn };
    if (before && before.sessionId === sessionId && before.checkedIn !== checkedIn) onChangeRef.current?.();
  }, [sessionId, checkedIn]);

  if (!data || data.roster_size === 0) return null;

  const details = isError
    ? "Can't update the count right now"
    : [data.late > 0 && `${data.late} late`, data.on_leave > 0 && `${data.on_leave} on leave`].filter(Boolean).join(' · ');

  if (size === 'inline') {
    return (
      <span
        className={cn('inline-flex items-center gap-1.5 text-body tabular-nums text-text-secondary', className)}
        title={details || undefined}
      >
        <PersonAvailable16Regular className={isError ? 'text-status-warning' : 'text-status-success'} aria-hidden />
        <span>
          <span className="font-semibold text-text-primary">{data.checked_in}</span> of {data.roster_size} checked in
        </span>
      </span>
    );
  }

  const large = size === 'projector';
  return (
    <div className={cn('w-full space-y-2', className)}>
      <p className={cn('tabular-nums text-text-primary', large ? 'text-title-2' : 'text-subheading')}>
        {data.checked_in} of {data.roster_size} checked in
      </p>
      <Progress
        value={(data.checked_in / data.roster_size) * 100}
        className={cn(large && 'h-2')}
        indicatorClassName="bg-status-success"
        aria-label="Students checked in"
      />
      {details && <p className={cn('text-text-muted', large ? 'text-body' : 'text-caption')}>{details}</p>}
    </div>
  );
};

export default CheckinCount;
