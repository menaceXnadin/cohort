/** Copies one term's timetable into another (`POST /schedules/copy`). */
import React, { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { api, parseApiError, type SemesterConfig } from '@/integrations/api/client';
import type { Faculty } from '@/integrations/api/types';
import { Checkbox, SelectField } from '@/components/fluent/fields';
import { Button } from './ui/button';
import { Label } from './ui/label';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from './ui/dialog';

const classes = (n: number) => `${n.toLocaleString()} ${n === 1 ? 'class' : 'classes'}`;
const termOption = (t: SemesterConfig) => ({
  value: t.id,
  label: `${t.semester_name} (${t.timetable_slots ? classes(t.timetable_slots) : 'empty'})`,
});
const semesters = [{ value: '', label: 'All semesters' }, ...Array.from({ length: 8 }, (_, i) => ({ value: i + 1, label: `Semester ${i + 1}` }))];

interface Props {
  /** Newest first, as the server returns them. */
  terms: SemesterConfig[];
  faculties: Faculty[];
  /** The term open on the page. */
  termId: number | null;
  onClose: () => void;
  onCopied: (toTermId: number) => void;
}

const CopyTimetableDialog: React.FC<Props> = ({ terms, faculties, termId, onClose, onCopied }) => {
  const queryClient = useQueryClient();
  // A term can be filled when it hasn't ended and another term has classes.
  const targets = terms.filter(
    (t) => t.state !== 'past' && t.is_active && terms.some((o) => o.id !== t.id && (o.timetable_slots ?? 0) > 0),
  );
  const [to, setTo] = useState(() => {
    const open = targets.find((t) => t.id === termId);
    const empty = open?.timetable_slots ? targets.find((t) => !t.timetable_slots) : undefined;
    return (empty ?? open ?? targets[0])?.id ?? null;
  });
  const sources = terms.filter((t) => t.id !== to && (t.timetable_slots ?? 0) > 0);
  const [chosenFrom, setFrom] = useState<number | null>(null);
  const from = (sources.find((t) => t.id === chosenFrom) ?? sources[0])?.id ?? null;
  const [facultyId, setFacultyId] = useState('');
  const [semester, setSemester] = useState('');
  const [teachers, setTeachers] = useState(true);

  const copy = useMutation({
    mutationFn: () =>
      api.schedules.copy({
        from_term_id: from!,
        to_term_id: to!,
        faculty_id: facultyId ? Number(facultyId) : undefined,
        semester: semester ? Number(semester) : undefined,
        include_teachers: teachers,
      }),
    onSuccess: (r) => {
      void queryClient.invalidateQueries({ queryKey: ['schedules'] });
      void queryClient.invalidateQueries({ queryKey: ['semester-config'] });
      const notes = [
        r.skipped > 0 && `${classes(r.skipped)} skipped because that slot is already taken.`,
        teachers && r.copied_without_teacher > 0 && `${classes(r.copied_without_teacher)} copied without a teacher.`,
      ].filter(Boolean);
      const title = r.found === 0 ? 'There was nothing to copy' : `${classes(r.copied)} copied`;
      (r.copied > 0 ? toast.success : toast.info)(title, { description: notes.join(' ') || undefined });
      onCopied(r.to_term_id);
    },
    onError: (err) => toast.error(parseApiError(err).message),
  });

  const problem = targets.length > 0
    ? null
    : terms.some((t) => t.timetable_slots)
      ? 'There is no other term to copy into. Create the next term in Semester Setup first.'
      : 'No term has a timetable to copy yet.';

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle className="text-section-title text-text-primary">Copy timetable</DialogTitle>
          <DialogDescription className="text-body text-text-muted">
            Active classes are added to the other term. Nothing already there is changed.
          </DialogDescription>
        </DialogHeader>
        {problem ? (
          <p className="py-2 text-body text-text-secondary">{problem}</p>
        ) : (
          <div className="grid gap-4 py-2 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="copy-from">From</Label>
              <SelectField id="copy-from" value={from} onChange={(v) => setFrom(Number(v))} options={sources.map(termOption)} />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="copy-to">To</Label>
              <SelectField id="copy-to" value={to} onChange={(v) => setTo(Number(v))} options={targets.map(termOption)} />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="copy-faculty">Faculty</Label>
              <SelectField
                id="copy-faculty"
                value={facultyId}
                onChange={setFacultyId}
                options={[{ value: '', label: 'All faculties' }, ...faculties.map((f) => ({ value: f.id, label: f.name }))]}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="copy-semester">Semester</Label>
              <SelectField id="copy-semester" value={semester} onChange={setSemester} options={semesters} />
            </div>
            <Checkbox
              className="sm:col-span-2"
              checked={teachers}
              onChange={(_, d) => setTeachers(d.checked === true)}
              label="Keep the same teachers"
            />
          </div>
        )}
        <DialogFooter className="gap-2">
          <Button variant="outline" onClick={onClose}>{problem ? 'Close' : 'Cancel'}</Button>
          {!problem && (
            <Button onClick={() => copy.mutate()} disabled={copy.isPending || !from || !to}>
              {copy.isPending ? 'Copying...' : 'Copy timetable'}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default CopyTimetableDialog;
