import React, { useState } from 'react';
import { keepPreviousData, useMutation, useQuery } from '@tanstack/react-query';
import { Delete16Regular } from '@fluentui/react-icons';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { DateField, SelectField, TimeField } from '@/components/fluent/fields';
import { useToast } from '@/hooks/use-toast';
import { api, type ExamDetail, type ResultClassRef } from '@/integrations/api/client';
import TeacherPicker, { type PickedTeacher } from './TeacherPicker';

interface ExamDialogProps {
  target: ResultClassRef & { subject_name: string; faculty_name: string };
  /** The exam as it is now; without it a new one is scheduled. */
  exam?: ExamDetail;
  period?: { exam_start: string | null; exam_end: string | null };
  onClose: () => void;
  onSaved: () => void;
}

const ExamDialog: React.FC<ExamDialogProps> = ({ target, exam, period, onClose, onSaved }) => {
  const { toast } = useToast();
  const [date, setDate] = useState(exam?.exam_date ?? period?.exam_start ?? '');
  const [start, setStart] = useState(exam?.start_time.slice(0, 5) ?? '10:00');
  const [end, setEnd] = useState(exam?.end_time.slice(0, 5) ?? '13:00');
  const [rooms, setRooms] = useState<{ id: number; invigilator: PickedTeacher | null }[]>(() =>
    (exam?.rooms ?? []).map((r) => ({
      id: r.room_id,
      invigilator: r.invigilator_id ? { id: r.invigilator_id, name: r.invigilator_name ?? '' } : null,
    })),
  );
  const timed = date !== '' && start !== '' && end !== '' && start < end;
  const all = useQuery({
    queryKey: ['exams', 'rooms', date, start, end, exam?.id],
    queryFn: () => api.exams.getRooms({ exam_date: date, start_time: start, end_time: end, exam_id: exam?.id }),
    enabled: timed,
    placeholderData: keepPreviousData,
  });
  const byId = new Map((all.data ?? []).map((r) => [r.id, r]));
  const free = rooms.reduce((sum, r) => sum + (byId.get(r.id)?.free ?? 0), 0);
  const choices = (all.data ?? []).filter((r) => r.is_active && r.free > 0 && !rooms.some((x) => x.id === r.id));
  const save = useMutation({
    mutationFn: () => {
      const { term_id, faculty_id, semester, subject_id } = target;
      return api.exams.save({ term_id, faculty_id, semester, subject_id }, {
        exam_date: date,
        start_time: start,
        end_time: end,
        rooms: rooms.map((r) => ({ room_id: r.id, invigilator_id: r.invigilator?.id ?? null })),
      });
    },
    onSuccess: () => {
      toast({ title: 'Exam saved' });
      onSaved();
    },
    onError: (error: Error) => toast({ title: 'Not saved', description: error.message, variant: 'destructive' }),
  });
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>{exam ? 'Change' : 'Schedule'} the exam in {target.subject_name}</DialogTitle>
          <DialogDescription>
            {target.faculty_name}, semester {target.semester}. Every student gets a seat in the rooms you choose.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-3">
            <div className="space-y-1.5">
              <Label htmlFor="exam-date">Date</Label>
              <DateField
                id="exam-date"
                required
                value={date}
                onChange={setDate}
                min={period?.exam_start ?? undefined}
                max={period?.exam_end ?? undefined}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="exam-start">Starts</Label>
              <TimeField id="exam-start" value={start} onChange={setStart} />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="exam-end">Ends</Label>
              <TimeField id="exam-end" value={end} onChange={setEnd} />
            </div>
          </div>
          {!timed && <p role="alert" className="text-caption text-status-error">Choose a date, and an end after the start.</p>}
          <section aria-label="Rooms" className="space-y-2">
            <div className="flex items-baseline justify-between gap-2">
              <Label htmlFor="exam-room">Rooms</Label>
              {rooms.length > 0 && <p className="text-caption text-text-muted">{free} free seats at that time</p>}
            </div>
            {rooms.map((r) => {
              const room = byId.get(r.id);
              const name = room?.name ?? exam?.rooms.find((x) => x.room_id === r.id)?.name ?? '';
              return (
                <div key={r.id} className="flex items-center gap-3">
                  <div className="w-2/5 min-w-0">
                    <p className="truncate text-body-strong text-text-primary">{name}</p>
                    <p className="text-caption text-text-muted">{room ? `${room.free} of ${room.capacity} seats free` : ' '}</p>
                  </div>
                  <div className="min-w-0 flex-1">
                    <TeacherPicker
                      aria-label={`Invigilator in ${name}`}
                      value={r.invigilator}
                      onChange={(invigilator) => setRooms((list) => list.map((x) => (x.id === r.id ? { ...x, invigilator } : x)))}
                    />
                  </div>
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={`Remove ${name}`}
                    onClick={() => setRooms((list) => list.filter((x) => x.id !== r.id))}
                  >
                    <Delete16Regular aria-hidden />
                  </Button>
                </div>
              );
            })}
            <SelectField
              id="exam-room"
              disabled={!timed || choices.length === 0}
              placeholder={all.data?.length === 0 ? 'Add rooms on the Rooms tab first' : choices.length === 0 ? 'No other free rooms' : 'Add a room'}
              value=""
              onChange={(id) => setRooms((list) => [...list, { id: Number(id), invigilator: null }])}
              options={choices.map((r) => ({ value: r.id, label: `${r.name} (${r.free} seats free)` }))}
            />
          </section>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button disabled={!timed || save.isPending} onClick={() => save.mutate()}>Save</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default ExamDialog;
