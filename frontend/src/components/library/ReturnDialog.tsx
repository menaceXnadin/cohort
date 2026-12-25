import React, { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { Textarea } from '@/components/ui/textarea';
import { api, type ReturnedBook } from '@/integrations/api/client';
import { countDays, money } from './format';

/** What the server says about a late copy (409 `fine_due`). */
export interface FineDue {
  name: string;
  title: string;
  number: string;
  days_late: number;
  fine: number;
}

/** A late book: charge the fine or let it go, then take it back. */
const ReturnDialog: React.FC<{ due: FineDue; onDone: (book: ReturnedBook) => void; onClose: () => void }> = ({ due, onDone, onClose }) => {
  const [fine, setFine] = useState<'charge' | 'waive'>('charge');
  const [note, setNote] = useState('');
  const save = useMutation({
    mutationFn: () => api.library.takeBack({ number: due.number, fine, note: fine === 'waive' ? note.trim() : null }),
    onSuccess: onDone,
  });
  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>{countDays(due.days_late)} late</DialogTitle>
          <DialogDescription>{due.name} is bringing back “{due.title}” (copy {due.number}).</DialogDescription>
        </DialogHeader>
        <RadioGroup value={fine} onValueChange={(v) => setFine(v as typeof fine)} aria-label="Fine" className="gap-3">
          <div className="flex items-center gap-2">
            <RadioGroupItem id="fine-charge" value="charge" />
            <Label htmlFor="fine-charge">Charge {money(due.fine)} to the fee account</Label>
          </div>
          <div className="flex items-center gap-2">
            <RadioGroupItem id="fine-waive" value="waive" />
            <Label htmlFor="fine-waive">No fine this time</Label>
          </div>
        </RadioGroup>
        {fine === 'waive' && (
          <div className="space-y-1.5">
            <Label htmlFor="fine-note">Why?</Label>
            <Textarea id="fine-note" rows={2} maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} />
          </div>
        )}
        {save.isError && <p role="alert" className="text-body text-status-error">{save.error.message}</p>}
        <DialogFooter className="gap-2">
          <Button variant="outline" disabled={save.isPending} onClick={onClose}>Cancel</Button>
          <Button disabled={save.isPending || (fine === 'waive' && !note.trim())} onClick={() => save.mutate()}>Take it back</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default ReturnDialog;
