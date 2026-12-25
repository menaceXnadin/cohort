import React, { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { DateField } from '@/components/fluent/fields';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { api, parseApiError, type FeeAccount } from '@/integrations/api/client';
import MoneyField from './MoneyField';
import { money, readMoney } from './format';

interface AdjustDialogProps {
  account: FeeAccount;
  kind: 'charge' | 'discount';
  onClose: () => void;
  onSaved: () => void;
}

/** A charge or a discount for one student. */
const AdjustDialog: React.FC<AdjustDialogProps> = ({ account, kind, onClose, onSaved }) => {
  const isCharge = kind === 'charge';
  const [description, setDescription] = useState('');
  const [amount, setAmount] = useState('');
  const [dueOn, setDueOn] = useState('');
  const value = readMoney(amount);
  const save = useMutation({
    mutationFn: (allowCredit: boolean) =>
      api.fees.adjust(account.student.id, {
        kind, description: description.trim(), amount: value ?? 0, due_on: isCharge ? dueOn : null, allow_credit: allowCredit,
      }),
    onSuccess: onSaved,
  });
  const tooMuch = save.isError && parseApiError(save.error).code === 'more_than_owed';
  const ready = !!description.trim() && value !== null && (!isCharge || !!dueOn) && !save.isPending;
  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>{isCharge ? 'Add a charge' : 'Give a discount'}</DialogTitle>
          <DialogDescription>
            Only for {account.student.name}, who {account.balance > 0 ? `owes ${money(account.balance)}` : 'owes nothing'}. They are notified.
          </DialogDescription>
        </DialogHeader>
        <form
          id="adjust-form"
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (ready) save.mutate(tooMuch);
          }}
        >
          <div className="space-y-1.5">
            <Label htmlFor="adjust-text">{isCharge ? 'What for' : 'Reason'}</Label>
            <Input
              id="adjust-text" value={description} maxLength={200} placeholder={isCharge ? 'Retake exam fee' : 'Merit scholarship'}
              onChange={(e) => setDescription(e.target.value)}
            />
          </div>
          <MoneyField
            id="adjust-amount" label="Amount (Rs.)" value={amount}
            onChange={(v) => {
              setAmount(v);
              save.reset();
            }}
          />
          {isCharge && (
            <div className="space-y-1.5">
              <Label htmlFor="adjust-due">Due date</Label>
              <DateField id="adjust-due" value={dueOn} onChange={setDueOn} required />
            </div>
          )}
          {save.isError && <p role="alert" className="text-body text-status-error">{save.error.message}.</p>}
        </form>
        <DialogFooter className="gap-2">
          <Button variant="outline" disabled={save.isPending} onClick={onClose}>Cancel</Button>
          <Button type="submit" form="adjust-form" disabled={!ready}>
            {save.isPending ? 'Saving…' : tooMuch ? 'Give it anyway' : isCharge ? 'Add charge' : 'Give discount'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default AdjustDialog;
