import React, { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { DateField } from '@/components/fluent/fields';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { api, type HostelStay } from '@/integrations/api/client';
import { today } from './format';

/** The student leaves the hostel, or a place they haven't taken yet is cancelled. */
const MoveOutDialog: React.FC<{ stay: HostelStay & { student: { name: string } }; onClose: () => void; onSaved: () => void }> = ({ stay, onClose, onSaved }) => {
  const [on, setOn] = useState(today());
  const save = useMutation({ mutationFn: () => api.hostel.endStay(stay.id, on), onSuccess: onSaved });
  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>{stay.has_begun ? `${stay.student.name} moves out` : `Cancel the place of ${stay.student.name}?`}</DialogTitle>
          <DialogDescription>
            {stay.hostel_name}, room {stay.room_number}. {stay.has_begun ? 'The bed is free again. Fees already charged stay on their account.' : "They haven't moved in yet. The bed is free again."}
          </DialogDescription>
        </DialogHeader>
        {stay.has_begun && (
          <div className="space-y-1.5">
            <Label htmlFor="out-day">Moved out on</Label>
            <DateField id="out-day" value={on} onChange={setOn} min={stay.moved_in} max={today()} required />
          </div>
        )}
        {save.isError && <p role="alert" className="text-body text-status-error">{save.error.message}</p>}
        <DialogFooter className="gap-2">
          <Button variant="outline" disabled={save.isPending} onClick={onClose}>Go back</Button>
          <Button variant="destructive" disabled={!on || save.isPending} onClick={() => save.mutate()}>{stay.has_begun ? 'Move out' : 'Cancel the place'}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default MoveOutDialog;
