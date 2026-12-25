import React, { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { DateField, SelectField } from '@/components/fluent/fields';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { api, parseApiError, type FeeAccount, type PaymentMethod } from '@/integrations/api/client';
import MoneyField from './MoneyField';
import { METHODS, money, newRequestId, readMoney } from './format';

interface PaymentDialogProps {
  account: FeeAccount;
  onClose: () => void;
  onSaved: (payment: { id: number; receipt_no: number }) => void;
}

/** Record money the office received from a student. */
const PaymentDialog: React.FC<PaymentDialogProps> = ({ account, onClose, onSaved }) => {
  const [amount, setAmount] = useState(account.balance > 0 ? String(account.balance) : '');
  const [method, setMethod] = useState<PaymentMethod>('cash');
  const [reference, setReference] = useState('');
  const [paidOn, setPaidOn] = useState(account.today);
  const [requestId] = useState(newRequestId); // the same for every try, so a lost answer can't record it twice
  const value = readMoney(amount);
  const save = useMutation({
    mutationFn: (allowCredit: boolean) =>
      api.fees.pay(account.student.id, {
        amount: value ?? 0, method, reference: reference.trim() || null, paid_on: paidOn, request_id: requestId, allow_credit: allowCredit,
      }),
    onSuccess: onSaved,
  });
  const tooMuch = save.isError && parseApiError(save.error).code === 'more_than_owed';
  const change = (set: (v: string) => void) => (v: string) => {
    set(v);
    save.reset();
  };
  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-h-[90dvh] max-w-md overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Record a payment</DialogTitle>
          <DialogDescription>
            {account.student.name} ({account.student.student_number}) {account.balance > 0 ? `owes ${money(account.balance)}` : 'owes nothing'}.
          </DialogDescription>
        </DialogHeader>
        <form
          id="payment-form"
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (value !== null && paidOn && !save.isPending) save.mutate(tooMuch);
          }}
        >
          <MoneyField id="payment-amount" label="Amount received (Rs.)" value={amount} onChange={change(setAmount)} />
          <div className="space-y-1.5">
            <Label htmlFor="payment-method">How it was paid</Label>
            <SelectField
              id="payment-method" value={method} onChange={(v) => setMethod(v as PaymentMethod)}
              options={Object.entries(METHODS).map(([v, label]) => ({ value: v, label }))}
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="payment-reference">Voucher, transaction or cheque number (optional)</Label>
            <Input id="payment-reference" value={reference} maxLength={100} onChange={(e) => setReference(e.target.value)} />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="payment-day">Date paid</Label>
            <DateField id="payment-day" value={paidOn} max={account.today} onChange={setPaidOn} required />
          </div>
          {save.isError && <p role="alert" className="text-body text-status-error">{save.error.message}.</p>}
        </form>
        <DialogFooter className="gap-2">
          <Button variant="outline" disabled={save.isPending} onClick={onClose}>Cancel</Button>
          <Button type="submit" form="payment-form" disabled={value === null || !paidOn || save.isPending}>
            {save.isPending ? 'Saving…' : tooMuch ? 'Record it anyway' : 'Record payment'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default PaymentDialog;
