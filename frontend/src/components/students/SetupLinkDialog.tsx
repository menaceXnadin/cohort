import React from 'react';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import SetupLink from './SetupLink';

/** Someone who was just added. Without `url` nothing is shown. */
export interface NewAccount {
  name: string;
  email: string;
  url?: string | null;
  expiresAt?: string | null;
}

/** After adding one person: the link with which they choose their password. */
const SetupLinkDialog: React.FC<{ account: NewAccount | null; onClose: () => void }> = ({ account, onClose }) =>
  account?.url ? (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      {/* The link can't be shown again, so a click next to the dialog doesn't close it. */}
      <DialogContent className="sm:max-w-lg" onInteractOutside={(e) => e.preventDefault()}>
        <DialogHeader>
          <DialogTitle>{account.name} was added</DialogTitle>
          <DialogDescription>They sign in with {account.email} and a password only they know.</DialogDescription>
        </DialogHeader>
        <SetupLink name={account.name} url={account.url} expiresAt={account.expiresAt ?? null} />
        <DialogFooter>
          <Button onClick={onClose}>Done</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  ) : null;

export default SetupLinkDialog;
