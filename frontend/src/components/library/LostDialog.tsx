import React, { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import MoneyField from '@/components/fees/MoneyField';
import { readMoney } from '@/components/fees/format';
import { api, type Loan } from '@/integrations/api/client';

interface LostDialogProps {
  loan: Loan;
  borrower: { name: string; is_student: boolean };
  price: number | null;
  onDone: () => void;
  onClose: () => void;
}

/** The borrower lost the book. A student can be charged for it. */
const LostDialog: React.FC<LostDialogProps> = ({ loan, borrower, price, onDone, onClose }) => {
  const [amount, setAmount] = useState(price ? String(price) : '');
  const [note, setNote] = useState('');
  const value = amount.trim() === '' ? 0 : readMoney(amount);
  const save = useMutation({
    mutationFn: () => api.library.reportLost(loan.id, { amount: borrower.is_student ? value ?? 0 : 0, note: note.trim() || null }),
    onSuccess: onDone,
  });
  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>Record this book as lost?</DialogTitle>
          <DialogDescription>
            “{loan.title}” (copy {loan.number}), lent to {borrower.name}. If it turns up later, put the copy back on the page of the book.
          </DialogDescription>
        </DialogHeader>
        {borrower.is_student && (
          <div>
            <MoneyField id="lost-amount" label="Charge to the fee account (Rs.)" value={amount} onChange={setAmount} />
            <p className="mt-1 text-caption text-text-muted">Leave it empty to charge nothing.</p>
          </div>
        )}
        <div className="space-y-1.5">
          <Label htmlFor="lost-note">Note (optional)</Label>
          <Textarea id="lost-note" rows={2} maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} />
        </div>
        {save.isError && <p role="alert" className="text-body text-status-error">{save.error.message}</p>}
        <DialogFooter className="gap-2">
          <Button variant="outline" disabled={save.isPending} onClick={onClose}>Cancel</Button>
          <Button variant="destructive" disabled={save.isPending || value === null} onClick={() => save.mutate()}>Record as lost</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default LostDialog;
