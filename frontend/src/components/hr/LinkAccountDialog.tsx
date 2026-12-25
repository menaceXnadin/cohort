import React, { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { api, type StaffAccountOption, type StaffRecord } from '@/integrations/api/client';
import AccountSearch from './AccountSearch';

/** For somebody recorded by name who got an account since. */
const LinkAccountDialog: React.FC<{ staff: StaffRecord; onClose: () => void; onSaved: () => void }> = ({ staff, onClose, onSaved }) => {
  const [account, setAccount] = useState<StaffAccountOption | null>(null);
  const save = useMutation({ mutationFn: () => api.hr.linkAccount(staff.id, account!.user_id), onSuccess: onSaved });
  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>Connect {staff.name} to an account</DialogTitle>
          <DialogDescription>They then see their contract, leave and payslips. The name comes from the account. This can't be undone.</DialogDescription>
        </DialogHeader>
        <div className="space-y-1.5">
          <Label htmlFor="link-account">Account</Label>
          <AccountSearch id="link-account" value={account} onChange={setAccount} />
        </div>
        {save.isError && <p role="alert" className="text-body text-status-error">{save.error.message}</p>}
        <DialogFooter className="gap-2">
          <Button variant="outline" disabled={save.isPending} onClick={onClose}>Cancel</Button>
          <Button disabled={!account || save.isPending} onClick={() => save.mutate()}>Connect</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default LinkAccountDialog;
