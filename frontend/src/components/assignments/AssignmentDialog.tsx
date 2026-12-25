import React, { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Checkbox, DateField, NumberField, TimeField } from '@/components/fluent/fields';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { fileSize } from '@/components/materials/files';
import { useToast } from '@/hooks/use-toast';
import { api, type Assignment, type ClassAssignments } from '@/integrations/api/client';
import FilePicker from './FilePicker';

interface AssignmentDialogProps {
  cls: ClassAssignments;
  /** Set to change this one instead of adding. */
  assignment?: Assignment;
  onClose: () => void;
  onSaved: () => void;
}

const AssignmentDialog: React.FC<AssignmentDialogProps> = ({ cls, assignment, onClose, onSaved }) => {
  const { toast } = useToast();
  const [title, setTitle] = useState(assignment?.title ?? '');
  const [instructions, setInstructions] = useState(assignment?.instructions ?? '');
  const [day, setDay] = useState(assignment?.due_at.slice(0, 10) ?? '');
  const [time, setTime] = useState(assignment?.due_at.slice(11, 16) ?? '23:59');
  const [allowLate, setAllowLate] = useState(assignment?.allow_late ?? true);
  const [hasMarks, setHasMarks] = useState(assignment ? assignment.max_marks !== null : true);
  const [maxMarks, setMaxMarks] = useState<number | null>(assignment?.max_marks ?? 20);
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: async () => {
      const terms = {
        title: title.trim(), instructions: instructions.trim(), due_at: `${day}T${time}`, allow_late: allowLate,
        max_marks: hasMarks ? maxMarks : null,
      };
      await (assignment ? api.assignments.change(assignment.id, terms) : api.assignments.add(cls, terms, file));
    },
    onSuccess: () => {
      toast({ title: assignment ? 'Changes saved' : cls.visible_from ? 'Assignment added' : 'Assignment added, and the class was told' });
      onSaved();
    },
    onError: (e: Error) => setError(e.message),
  });
  const ready = !!title.trim() && !!day && !!time && (!hasMarks || !!maxMarks);

  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-h-[90dvh] max-w-lg overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{assignment ? 'Change assignment' : 'New assignment'}</DialogTitle>
          <DialogDescription>
            {assignment ? 'Students see the change at once. A new due time is announced to them.' : `For ${cls.faculty_name}, semester ${cls.semester}, ${cls.subject_name}.`}
          </DialogDescription>
        </DialogHeader>
        <form
          id="assignment-form"
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            setError(null);
            if (ready && !save.isPending) save.mutate();
          }}
        >
          <div className="space-y-1.5">
            <Label htmlFor="assignment-title">Title</Label>
            <Input id="assignment-title" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="assignment-instructions">Instructions (optional)</Label>
            <Textarea
              id="assignment-instructions" rows={5} value={instructions} maxLength={10000}
              onChange={(e) => setInstructions(e.target.value)}
            />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="assignment-day">Due date</Label>
              <DateField id="assignment-day" value={day} onChange={setDay} min={cls.term_start} max={cls.term_end} required />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="assignment-time">Due time</Label>
              <TimeField id="assignment-time" value={time} onChange={setTime} />
            </div>
          </div>
          <Checkbox
            label="Accept work after the due time (it is shown as late)"
            checked={allowLate}
            onChange={(_, data) => setAllowLate(data.checked === true)}
          />
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <Checkbox label="Give marks" checked={hasMarks} onChange={(_, data) => setHasMarks(data.checked === true)} />
            {hasMarks && (
              <div className="flex items-center gap-2">
                <Label htmlFor="assignment-marks">Full marks</Label>
                <NumberField id="assignment-marks" className="w-28" min={1} max={1000} value={maxMarks} onChange={setMaxMarks} />
              </div>
            )}
          </div>
          {assignment ? (
            assignment.file_name && <p className="break-all text-caption text-text-muted">File: {assignment.file_name}. It can&apos;t be replaced.</p>
          ) : (
            <div className="flex flex-wrap items-center gap-3">
              <FilePicker
                label={file ? 'Choose another file' : 'Add a file (optional)'}
                types={cls.file_types}
                disabled={save.isPending}
                onError={setError}
                onChoose={([chosen]) => {
                  const tooLarge = chosen.size > cls.max_file_size;
                  setError(tooLarge ? `${chosen.name} is ${fileSize(chosen.size)}. A file can be at most ${fileSize(cls.max_file_size)}.` : null);
                  if (!tooLarge) setFile(chosen);
                }}
              />
              {file && <span className="min-w-0 break-all text-body text-text-primary">{file.name} · {fileSize(file.size)}</span>}
            </div>
          )}
          {error && <p role="alert" className="text-body text-status-error">{error}</p>}
        </form>
        <DialogFooter className="gap-2">
          <Button variant="outline" disabled={save.isPending} onClick={onClose}>Cancel</Button>
          <Button type="submit" form="assignment-form" disabled={!ready || save.isPending}>
            {save.isPending ? 'Saving…' : assignment ? 'Save' : 'Add assignment'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default AssignmentDialog;
