import React, { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { DateField } from '@/components/fluent/fields';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { api, type HostelStay, type HostelStudent } from '@/integrations/api/client';
import RoomChoice from './RoomChoice';
import StudentSearch from './StudentSearch';
import { today } from './format';

interface PlaceDialogProps {
  /** Set to move this person instead of giving somebody a place. */
  stay?: HostelStay & { student: { name: string } };
  /** Chosen already when it opens. */
  start?: { hostelId: number; roomId: number | null };
  onClose: () => void;
  onSaved: (message: string) => void;
}

/** Give a student a bed, or move them to another room. */
const PlaceDialog: React.FC<PlaceDialogProps> = ({ stay, start, onClose, onSaved }) => {
  const [student, setStudent] = useState<HostelStudent | null>(null);
  const [choice, setChoice] = useState<{ hostelId: number | null; roomId: number | null }>(start ?? { hostelId: stay?.hostel_id ?? null, roomId: null });
  const [on, setOn] = useState(today());
  const askDay = !stay || stay.has_begun;
  const save = useMutation({
    mutationFn: async () => {
      if (stay) await api.hostel.move(stay.id, choice.roomId!, on);
      else await api.hostel.givePlace(student!.id, choice.roomId!, on);
    },
    onSuccess: () => onSaved(stay ? `${stay.student.name} moved` : `${student!.name} has a place`),
  });
  const ready = (!!stay || !!student) && choice.roomId !== null && !!on;
  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>{stay ? `Move ${stay.student.name}` : 'Give a student a place'}</DialogTitle>
          <DialogDescription>
            {stay ? `Now in ${stay.hostel_name}, room ${stay.room_number}. They are notified.` : 'The bed is kept from now on, also when they move in later. They are notified.'}
          </DialogDescription>
        </DialogHeader>
        <form
          id="place-form"
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (ready && !save.isPending) save.mutate();
          }}
        >
          {!stay && (
            <div className="space-y-1.5">
              <Label htmlFor="place-student">Student</Label>
              <StudentSearch id="place-student" value={student} onChange={setStudent} />
            </div>
          )}
          <RoomChoice hostelId={choice.hostelId} roomId={choice.roomId} except={stay?.room_id} onChange={(hostelId, roomId) => setChoice({ hostelId, roomId })} />
          {askDay && (
            <div className="space-y-1.5">
              <Label htmlFor="place-day">{stay ? 'Moved on' : 'Moves in on'}</Label>
              <DateField id="place-day" value={on} onChange={setOn} min={stay?.moved_in} max={stay ? today() : undefined} required />
              {stay && on === stay.moved_in && <p className="text-caption text-text-muted">This is the day they moved in, so the room is corrected.</p>}
            </div>
          )}
          {save.isError && <p role="alert" className="text-body text-status-error">{save.error.message}</p>}
        </form>
        <DialogFooter className="gap-2">
          <Button variant="outline" disabled={save.isPending} onClick={onClose}>Cancel</Button>
          <Button type="submit" form="place-form" disabled={!ready || save.isPending}>{stay ? 'Move' : 'Give the place'}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default PlaceDialog;
