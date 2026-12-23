import { useQuery } from '@tanstack/react-query';
import { api } from '@/integrations/api/client';

/** Saved staff notes about one student, newest first. */
export const useStudentNotes = (studentId: string) =>
  useQuery({
    queryKey: ['student-notes', studentId],
    queryFn: () => api.students.getNotes(studentId),
    enabled: !!studentId,
  });
