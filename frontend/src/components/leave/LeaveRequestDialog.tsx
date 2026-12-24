import React, { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { DateField, SelectField } from '@/components/fluent/fields';
import { useToast } from '@/hooks/use-toast';
import { api, type LeaveType, type MyLeavePage } from '@/integrations/api/client';
import { LEAVE_TYPES } from './format';

interface LeaveRequestDialogProps {
  limits: Pick<MyLeavePage, 'earliest_start' | 'latest_start' | 'max_days'>;
  onClose: () => void;
  onSaved: () => void;
}

const LeaveRequestDialog: React.FC<LeaveRequestDialogProps> = ({ limits, onClose, onSaved }) => {
  const { toast } = useToast();
  const [type, setType] = useState<LeaveType>('sick');
  const [start, setStart] = useState('');
  const [end, setEnd] = useState('');
  const [reason, setReason] = useState('');
  const send = useMutation({
    mutationFn: () => api.leave.request({ leave_type: type, start_date: start, end_date: end, reason: reason.trim() }),
    onSuccess: () => {
      toast({ title: 'Request sent', description: 'You get a notification when it is decided.' });
      onSaved();
    },
    onError: (error: Error) => toast({ title: 'Not sent', description: error.message, variant: 'destructive' }),
  });
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>Request leave</DialogTitle>
          <DialogDescription>An administrator decides on your request. One request covers at most {limits.max_days} days.</DialogDescription>
        </DialogHeader>
        <form
          id="leave-form"
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            send.mutate();
          }}
        >
          <div className="space-y-1.5">
            <Label htmlFor="leave-type">Type</Label>
            <SelectField
              id="leave-type"
              value={type}
              onChange={(value) => setType(value as LeaveType)}
              options={Object.entries(LEAVE_TYPES).map(([value, label]) => ({ value, label }))}
            />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="leave-start">First day</Label>
              <DateField
                id="leave-start"
                value={start}
                min={limits.earliest_start}
                max={limits.latest_start}
                onChange={(value) => {
                  setStart(value);
                  if (!end || end < value) setEnd(value);
                }}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="leave-end">Last day</Label>
              <DateField id="leave-end" value={end} min={start || limits.earliest_start} onChange={setEnd} />
            </div>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="leave-reason">Reason</Label>
            <Textarea
              id="leave-reason"
              value={reason}
              maxLength={1000}
              aria-describedby="leave-reason-hint"
              onChange={(e) => setReason(e.target.value)}
            />
            <p id="leave-reason-hint" className="text-caption text-text-muted">Only you and the administrators who decide on leave can read this.</p>
          </div>
        </form>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button type="submit" form="leave-form" disabled={!start || !end || end < start || !reason.trim() || send.isPending}>
            Send request
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default LeaveRequestDialog;
