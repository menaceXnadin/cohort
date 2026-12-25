import React, { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Checkbox, NumberField } from '@/components/fluent/fields';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import MoneyField from '@/components/fees/MoneyField';
import { readMoney } from '@/components/fees/format';
import { api, type HostelRoom } from '@/integrations/api/client';

interface RoomDialogProps {
  hostelId: number;
  /** Set to change this one instead of adding. */
  room?: HostelRoom;
  onClose: () => void;
  onSaved: (added: number) => void;
}

const MOST = 100;

/** Add any number of alike rooms, or change one. */
const RoomDialog: React.FC<RoomDialogProps> = ({ hostelId, room, onClose, onSaved }) => {
  const [text, setText] = useState(room?.number ?? '');
  const [floor, setFloor] = useState(room?.floor ?? '');
  const [beds, setBeds] = useState<number | null>(room?.beds ?? 2);
  const [fee, setFee] = useState(room?.monthly_fee ? String(room.monthly_fee) : '');
  const [inUse, setInUse] = useState(room?.in_use ?? true);
  const numbers = room ? [text.trim()].filter(Boolean) : text.split(/[\n,;]+/).map((n) => n.trim()).filter(Boolean);
  const numbersOk = numbers.length >= 1 && numbers.length <= MOST && numbers.every((n) => n.length <= 20);
  const amount = fee.trim() === '' ? null : readMoney(fee);
  const ready = numbersOk && beds !== null && Number.isInteger(beds) && beds >= 1 && beds <= 50 && (fee.trim() === '' || amount !== null);
  const save = useMutation({
    mutationFn: async () => {
      const values = { floor: floor.trim() || null, beds: beds ?? 1, monthly_fee: amount };
      if (!room) return (await api.hostel.addRooms(hostelId, { ...values, numbers })).added;
      await api.hostel.changeRoom(room.id, { ...values, number: numbers[0], in_use: inUse });
      return 0;
    },
    onSuccess: onSaved,
  });
  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-h-[90dvh] max-w-md overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{room ? `Change room ${room.number}` : 'Add rooms'}</DialogTitle>
          <DialogDescription>{room ? 'A new fee counts from the next month you charge.' : 'Add rooms that are alike in one go.'}</DialogDescription>
        </DialogHeader>
        <form
          id="room-form"
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (ready && !save.isPending) save.mutate();
          }}
        >
          <div className="space-y-1.5">
            <Label htmlFor="room-numbers">{room ? 'Number' : 'Room numbers, one per line'}</Label>
            {room ? (
              <Input id="room-numbers" value={text} maxLength={20} onChange={(e) => setText(e.target.value)} />
            ) : (
              <Textarea
                id="room-numbers" rows={4} value={text} aria-invalid={text.trim() !== '' && !numbersOk} aria-describedby={text.trim() !== '' && !numbersOk ? 'room-numbers-error' : undefined}
                onChange={(e) => setText(e.target.value)}
              />
            )}
            {!room && text.trim() !== '' && !numbersOk && (
              <p id="room-numbers-error" className="text-caption text-status-error">Up to {MOST} numbers of 20 characters each.</p>
            )}
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="room-floor">Floor (optional)</Label>
              <Input id="room-floor" value={floor} maxLength={20} onChange={(e) => setFloor(e.target.value)} />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="room-beds">{room ? 'Beds' : 'Beds in each'}</Label>
              <NumberField id="room-beds" min={1} max={50} value={beds} onChange={setBeds} />
            </div>
          </div>
          <div>
            <MoneyField id="room-fee" label="Fee per student and month (Rs.)" value={fee} onChange={setFee} />
            <p className="mt-1 text-caption text-text-muted">Leave it empty if living here is free.</p>
          </div>
          {room && <Checkbox label="In use" checked={inUse} disabled={room.residents.length > 0} onChange={(_, d) => setInUse(d.checked === true)} />}
          {save.isError && <p role="alert" className="text-body text-status-error">{save.error.message}</p>}
        </form>
        <DialogFooter className="gap-2">
          <Button variant="outline" disabled={save.isPending} onClick={onClose}>Cancel</Button>
          <Button type="submit" form="room-form" disabled={!ready || save.isPending}>{room ? 'Save' : 'Add'}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default RoomDialog;
