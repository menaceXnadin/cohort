import React, { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';

interface ReasonDialogProps {
  title: string;
  description: string;
  action: string;
  /** Who reads the reason. */
  hint?: string;
  run: (reason: string) => Promise<unknown>;
  onDone: () => void;
  onClose: () => void;
}

/** Asks why before something is cancelled. */
const ReasonDialog: React.FC<ReasonDialogProps> = ({ title, description, action, hint = 'Students are told this.', run, onDone, onClose }) => {
  const [reason, setReason] = useState('');
  const act = useMutation({ mutationFn: () => run(reason.trim()), onSuccess: onDone });
  return (
    <Dialog open onOpenChange={(open) => !open && !act.isPending && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        <div className="space-y-1.5">
          <Label htmlFor="fee-reason">Reason</Label>
          <Textarea id="fee-reason" rows={3} value={reason} maxLength={300} aria-describedby="fee-reason-hint" onChange={(e) => setReason(e.target.value)} />
          <p id="fee-reason-hint" className="text-caption text-text-muted">{hint}</p>
        </div>
        {act.isError && <p role="alert" className="text-body text-status-error">{act.error.message}</p>}
        <DialogFooter className="gap-2">
          <Button variant="outline" disabled={act.isPending} onClick={onClose}>Go back</Button>
          <Button variant="destructive" disabled={!reason.trim() || act.isPending} onClick={() => act.mutate()}>{action}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default ReasonDialog;
