import React from 'react';
import { useQuery } from '@tanstack/react-query';
import { Person48Regular } from '@fluentui/react-icons';
import { api } from '@/integrations/api/client';
import { cn } from '@/lib/utils';

const asDataUrl = (blob: Blob) =>
  new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });

/** A frame with the picture, or an outline of a person. */
export const PhotoFrame: React.FC<{ src?: string; alt: string; className?: string }> = ({ src, alt, className }) => (
  <div
    className={cn(
      'grid h-36 w-28 shrink-0 place-items-center overflow-hidden rounded-md border border-border-default bg-surface-subtle text-text-muted',
      className
    )}
  >
    {src ? <img src={src} alt={alt} className="h-full w-full object-cover" /> : <Person48Regular aria-hidden />}
  </div>
);

/** The photo the office has of a student. `photoAt` is when it was added; null when there is none. */
const StudentPhoto: React.FC<{ studentId: string | number; name: string; photoAt?: string | null; className?: string }> = ({
  studentId,
  name,
  photoAt,
  className,
}) => {
  const { data } = useQuery({
    queryKey: ['student-photo', String(studentId), photoAt],
    queryFn: async () => asDataUrl(await api.students.getPhoto(studentId)),
    enabled: !!photoAt,
    staleTime: Infinity,
  });
  return <PhotoFrame src={data} alt={`Photo of ${name}`} className={className} />;
};

export default StudentPhoto;
