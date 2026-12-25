import React, { useRef } from 'react';
import { useMutation } from '@tanstack/react-query';
import { CheckmarkCircle16Filled, ImageAdd20Regular } from '@fluentui/react-icons';
import { Button } from '@/components/ui/button';
import { api, parseApiError } from '@/integrations/api/client';
import { readPhoto } from '@/lib/photo';
import PhotoRules from './PhotoRules';
import StudentPhoto, { PhotoFrame } from './StudentPhoto';

interface Props {
  /** The newly chosen photo (data URL), once the server has accepted it. */
  value?: string;
  onChange: (photo: string | undefined) => void;
  onChecking: (checking: boolean) => void;
  /** The student being edited; shows their present photo until another is chosen. */
  student?: { id: string; name: string; photoAt?: string | null };
  error?: string;
  disabled?: boolean;
}

/** Choose a student's photo; the server checks at once that it shows one clear face. */
const StudentPhotoField: React.FC<Props> = ({ value, onChange, onChecking, student, error, disabled }) => {
  const picker = useRef<HTMLInputElement>(null);
  const check = useMutation({
    mutationFn: async (file: File) => {
      const photo = await readPhoto(file);
      await api.students.checkPhoto(photo);
      return photo;
    },
    onMutate: () => {
      onChange(undefined);
      onChecking(true);
    },
    onSuccess: onChange,
    onSettled: () => onChecking(false),
  });
  const problem = check.error ? parseApiError(check.error).message : error;
  const hasPhoto = !!value || !!student?.photoAt;

  return (
    <div className="flex flex-col gap-4 sm:flex-row">
      <div className="flex shrink-0 flex-row items-center gap-3 sm:w-36 sm:flex-col sm:items-stretch">
        {value || !student ? (
          <PhotoFrame src={value} alt="Chosen photo" className="sm:h-44 sm:w-36" />
        ) : (
          <StudentPhoto studentId={student.id} name={student.name} photoAt={student.photoAt} className="sm:h-44 sm:w-36" />
        )}
        {/* Opens the system's file window; the browser's own file control is never shown */}
        <input
          ref={picker}
          type="file"
          accept="image/*"
          className="hidden"
          aria-label="Photo of the student"
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) check.mutate(file);
            e.target.value = ''; // so the same file can be chosen again
          }}
        />
        <Button type="button" variant="outline" disabled={disabled || check.isPending} onClick={() => picker.current?.click()}>
          <ImageAdd20Regular aria-hidden />
          {check.isPending ? 'Checking…' : hasPhoto ? 'Change photo' : 'Choose a photo'}
        </Button>
      </div>
      <div className="min-w-0 flex-1 space-y-2">
        <PhotoRules />
        <div aria-live="polite">
          {check.isPending ? (
            <p className="text-caption text-text-muted">Checking that the face is clear…</p>
          ) : problem ? (
            <p className="text-caption text-status-error">{problem}</p>
          ) : value ? (
            <p className="flex items-center gap-1 text-caption text-status-success">
              <CheckmarkCircle16Filled aria-hidden /> The face is clear. You can use this photo.
            </p>
          ) : student?.photoAt ? (
            <p className="text-caption text-text-muted">Added on {new Date(student.photoAt).toLocaleDateString(undefined, { dateStyle: 'long' })}</p>
          ) : (
            student && <p className="text-caption text-text-muted">No photo yet. This student can&apos;t register their face until you add one.</p>
          )}
        </div>
      </div>
    </div>
  );
};

export default StudentPhotoField;
