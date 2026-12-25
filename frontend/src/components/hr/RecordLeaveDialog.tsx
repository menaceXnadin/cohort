import React, { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { DateField, SelectField } from '@/components/fluent/fields';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { LEAVE_TYPES } from '@/components/leave/format';
import { api, type LeaveType, type StaffRecord } from '@/integrations/api/client';

/** Leave that was agreed on without a request in Cohort. */
const RecordLeaveDialog: React.FC<{ staff: StaffRecord; onClose: () => void; onSaved: () => void }> = ({ staff, onClose, onSaved }) => {
  const [type, setType] = useState<LeaveType>('sick');
  const [start, setStart] = useState('');
  const [end, setEnd] = useState('');
  const [reason, setReason] = useState('');
  const save = useMutation({
    mutationFn: () => api.hr.recordLeave(staff.id, { leave_type: type, start_date: start, end_date: end, reason: reason.trim() }),
    onSuccess: onSaved,
  });
  const ready = start !== '' && end >= start && reason.trim() !== '';
  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>Record leave of {staff.name}</DialogTitle>
          <DialogDescription>It counts as approved right away. Days off and holidays in between aren't counted.</DialogDescription>
        </DialogHeader>
        <form
          id="staff-leave-form"
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (ready && !save.isPending) save.mutate();
          }}
        >
          <div className="space-y-1.5">
            <Label htmlFor="staff-leave-type">Type</Label>
            <SelectField
              id="staff-leave-type" value={type} onChange={(v) => setType(v as LeaveType)}
              options={Object.entries(LEAVE_TYPES).map(([value, label]) => ({ value, label }))}
            />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="staff-leave-start">First day</Label>
              <DateField
                id="staff-leave-start" value={start}
                onChange={(v) => {
                  setStart(v);
                  if (!end || end < v) setEnd(v);
                }}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="staff-leave-end">Last day</Label>
              <DateField id="staff-leave-end" value={end} min={start || undefined} onChange={setEnd} />
            </div>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="staff-leave-reason">Reason</Label>
            <Textarea id="staff-leave-reason" rows={2} value={reason} maxLength={1000} aria-describedby="staff-leave-hint" onChange={(e) => setReason(e.target.value)} />
            <p id="staff-leave-hint" className="text-caption text-text-muted">Shown on the Leave page to those who decide on leave.</p>
          </div>
          {save.isError && <p role="alert" className="text-body text-status-error">{save.error.message}</p>}
        </form>
        <DialogFooter className="gap-2">
          <Button variant="outline" disabled={save.isPending} onClick={onClose}>Cancel</Button>
          <Button type="submit" form="staff-leave-form" disabled={!ready || save.isPending}>Record</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default RecordLeaveDialog;
