import React from 'react';
import { useQuery } from '@tanstack/react-query';
import { api, type CheckinProgress } from '@/integrations/api/client';
import { StageBusy } from './CameraStage';

const REFRESH_MS = 2_000;

const timeLeft = (seconds: number | null): string => {
  if (seconds === null) return '';
  if (seconds >= 90) return `about ${Math.round(seconds / 60)} minutes`;
  return `about ${Math.max(5, Math.ceil(seconds / 5) * 5)} seconds`;
};

const describe = (progress: CheckinProgress | undefined, checking: string): { title: string; detail: string } => {
  if (progress?.state !== 'waiting') {
    return { title: 'Checking…', detail: checking };
  }
  const place = progress.ahead > 0 ? `${progress.ahead} ahead of you` : "You're next";
  const wait = timeLeft(progress.estimated_seconds);
  return {
    title: "You're in line",
    detail: `${wait ? `${place}, ${wait} left` : place}. Your photos are sent; keep this page open.`,
  };
};

/** Shown while a check-in or a face test runs. Mounted only then, so nothing is asked at other times. */
const CheckinWaiting: React.FC<{ checking?: string }> = ({
  checking = "Verifying it's you and recording your attendance.",
}) => {
  const { data } = useQuery({
    queryKey: ['checkin-progress'],
    queryFn: () => api.faceRecognition.getCheckinProgress(),
    staleTime: 0,
    gcTime: 0,
    refetchInterval: REFRESH_MS,
    retry: false,
  });
  const { title, detail } = describe(data, checking);
  return (
    <>
      <StageBusy title={title} detail={detail} />
      {/* The place changes every few seconds; only the step itself is read out. */}
      <span className="sr-only" role="status">
        {title}
      </span>
    </>
  );
};

export default CheckinWaiting;
