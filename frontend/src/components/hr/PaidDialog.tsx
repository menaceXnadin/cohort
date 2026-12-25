import React, { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { DateField } from '@/components/fluent/fields';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { api, type SalaryMonth } from '@/integrations/api/client';
import { monthName, today } from './format';

const PaidDialog: React.FC<{ month: SalaryMonth; onClose: () => void; onSaved: () => void }> = ({ month, onClose, onSaved }) => {
  const [on, setOn] = useState(today());
  const save = useMutation({ mutationFn: () => api.hr.setPaid(month.id, on), onSuccess: onSaved });
  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>{monthName(month.month)} is paid</DialogTitle>
          <DialogDescription>Cohort doesn't send money. Record the day you paid the salaries at the bank; it is shown on the payslips.</DialogDescription>
        </DialogHeader>
        <div className="space-y-1.5">
          <Label htmlFor="paid-on">Paid on</Label>
          <DateField id="paid-on" value={on} min={month.month} max={today()} required onChange={setOn} />
        </div>
        {save.isError && <p role="alert" className="text-body text-status-error">{save.error.message}</p>}
        <DialogFooter className="gap-2">
          <Button variant="outline" disabled={save.isPending} onClick={onClose}>Cancel</Button>
          <Button disabled={!on || save.isPending} onClick={() => save.mutate()}>Save</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default PaidDialog;
