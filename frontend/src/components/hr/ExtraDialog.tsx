import React, { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { SelectField } from '@/components/fluent/fields';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import MoneyField from '@/components/fees/MoneyField';
import { api, type SalaryMonth, type SalarySlip } from '@/integrations/api/client';
import { monthName, readMoney } from './format';

/** A bonus, an advance or a correction for one person in one month. */
const ExtraDialog: React.FC<{ month: SalaryMonth; slip: SalarySlip; onClose: () => void; onSaved: () => void }> = ({ month, slip, onClose, onSaved }) => {
  const [sign, setSign] = useState('plus');
  const [label, setLabel] = useState('');
  const [text, setText] = useState('');
  const amount = readMoney(text);
  const ready = label.trim() !== '' && amount !== null;
  const save = useMutation({
    mutationFn: () => api.hr.addExtra(month.id, { staff_id: slip.staff_id, label: label.trim(), amount: sign === 'minus' ? -amount! : amount! }),
    onSuccess: onSaved,
  });
  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>One-off pay for {slip.name}</DialogTitle>
          <DialogDescription>Only in {monthName(month.month)}. What repeats each month belongs in the contract.</DialogDescription>
        </DialogHeader>
        <form
          id="extra-form"
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (ready && !save.isPending) save.mutate();
          }}
        >
          <div className="space-y-1.5">
            <Label htmlFor="extra-sign">Add or take off</Label>
            <SelectField id="extra-sign" value={sign} onChange={setSign} options={[{ value: 'plus', label: 'Add to the pay' }, { value: 'minus', label: 'Take off the pay' }]} />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="extra-label">What for</Label>
            <Input id="extra-label" value={label} maxLength={100} placeholder={sign === 'plus' ? 'Festival bonus' : 'Advance paid in cash'} onChange={(e) => setLabel(e.target.value)} />
          </div>
          <MoneyField id="extra-amount" label="Amount (Rs.)" value={text} onChange={setText} />
          {save.isError && <p role="alert" className="text-body text-status-error">{save.error.message}</p>}
        </form>
        <DialogFooter className="gap-2">
          <Button variant="outline" disabled={save.isPending} onClick={onClose}>Cancel</Button>
          <Button type="submit" form="extra-form" disabled={!ready || save.isPending}>Save</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default ExtraDialog;
