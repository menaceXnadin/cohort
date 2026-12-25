import React, { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { DateField, SelectField } from '@/components/fluent/fields';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { api, type HostelSummary } from '@/integrations/api/client';
import { billMonths, count, day, money, monthName, today } from './format';

/** Put one month's fee on the account of everyone who lives in a hostel. Shows first whom it reaches. */
const ChargeDialog: React.FC<{ hostels: HostelSummary[]; onClose: () => void; onSaved: (charged: number) => void }> = ({ hostels, onClose, onSaved }) => {
  const [hostelId, setHostelId] = useState<number | null>(hostels.length === 1 ? hostels[0].id : null);
  const [month, setMonth] = useState(`${today().slice(0, 8)}01`);
  const [dueOn, setDueOn] = useState('');
  const preview = useQuery({
    queryKey: ['hostel', 'preview', hostelId, month],
    queryFn: () => api.hostel.previewBill(hostelId!, month),
    enabled: hostelId !== null,
  });
  const save = useMutation({ mutationFn: () => api.hostel.charge({ hostel_id: hostelId!, month, due_on: dueOn }), onSuccess: ({ charged }) => onSaved(charged) });
  const p = preview.data;
  const ready = !!p && p.students > 0 && !!dueOn;
  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>Charge a month</DialogTitle>
          <DialogDescription>Everyone who lives in the hostel during the month pays the full fee of their room once.</DialogDescription>
        </DialogHeader>
        <form
          id="charge-form"
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (ready && !save.isPending) save.mutate();
          }}
        >
          <div className="space-y-1.5">
            <Label htmlFor="charge-hostel">Hostel</Label>
            <SelectField
              id="charge-hostel" value={hostelId} placeholder="Choose a hostel" options={hostels.map((h) => ({ value: h.id, label: h.name }))}
              onChange={(v) => {
                setHostelId(Number(v));
                save.reset();
              }}
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="charge-month">Month</Label>
            <SelectField
              id="charge-month" value={month} options={billMonths().map((m) => ({ value: m, label: monthName(m) }))}
              onChange={(v) => {
                setMonth(v);
                save.reset();
              }}
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="charge-due">Due date</Label>
            <DateField id="charge-due" value={dueOn} onChange={setDueOn} required />
          </div>
          {hostelId !== null && (
            <div role="status" className="rounded-md bg-surface-subtle px-4 py-3 text-body text-text-secondary">
              {preview.isError ? <span className="text-status-error">{preview.error.message}</span>
                : !p ? 'Counting…'
                  : p.students === 0 ? (p.due_on ? 'Everyone is already charged for this month.' : 'Nobody lived in a room with a fee this month.')
                    : `${count(p.students, 'student')}, ${money(p.amount)} in total.${p.due_on ? ` The others were charged before, due ${day(p.due_on)}.` : ''}`}
            </div>
          )}
          {save.isError && <p role="alert" className="text-body text-status-error">{save.error.message}</p>}
        </form>
        <DialogFooter className="gap-2">
          <Button variant="outline" disabled={save.isPending} onClick={onClose}>Cancel</Button>
          <Button type="submit" form="charge-form" disabled={!ready || save.isPending}>{save.isPending ? 'Charging…' : 'Charge'}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default ChargeDialog;
