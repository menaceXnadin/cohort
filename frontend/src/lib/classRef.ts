import type { ResultClassRef } from '@/integrations/api/client';

/** A class (term, faculty, semester, subject) as it stands in the address: `?class=3-1-2-14`. */
export const refToText = (c: ResultClassRef) => [c.term_id, c.faculty_id, c.semester, c.subject_id].join('-');

export const textToRef = (text: string | null): ResultClassRef | null => {
  const ids = (text ?? '').split('-').map(Number);
  if (ids.length !== 4 || !ids.every((n) => Number.isInteger(n) && n > 0)) return null;
  const [term_id, faculty_id, semester, subject_id] = ids;
  return { term_id, faculty_id, semester, subject_id };
};
