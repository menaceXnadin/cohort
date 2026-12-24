import React, { useEffect, useState } from 'react';
import {
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogSurface,
  DialogTitle,
} from '@fluentui/react-components';
import { Button } from '@/components/ui/button';
import { connectConfirmDialog, type ConfirmRequest } from '@/lib/confirmDialog';

/**
 * Runs `then` once no menu is open. A menu that is still closing takes the focus back and hides
 * the rest of the page from screen readers, including a dialog opened from one of its items.
 */
const afterMenuCloses = (then: () => void, triesLeft = 20) => {
  if (triesLeft > 0 && document.querySelector('[role="menu"]')) {
    window.setTimeout(() => afterMenuCloses(then, triesLeft - 1), 30);
  } else {
    window.setTimeout(then, 0);
  }
};

/** Shows the questions asked with `confirmDialog()`. */
const ConfirmDialogHost: React.FC = () => {
  const [request, setRequest] = useState<ConfirmRequest | null>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    connectConfirmDialog((next) => {
      afterMenuCloses(() => {
        setRequest(next);
        setOpen(true);
      });
    });
    return () => connectConfirmDialog(null);
  }, []);

  // The text stays in place while the dialog animates out.
  const answer = (ok: boolean) => {
    request?.resolve(ok);
    setOpen(false);
  };

  return (
    <Dialog modalType="alert" open={open} onOpenChange={(_, data) => !data.open && answer(false)}>
      <DialogSurface>
        <DialogBody>
          <DialogTitle>{request?.title}</DialogTitle>
          <DialogContent>{request?.description}</DialogContent>
          <DialogActions>
            <Button variant="outline" onClick={() => answer(false)}>Cancel</Button>
            <Button variant={request?.destructive ? 'destructive' : 'default'} onClick={() => answer(true)}>
              {request?.action}
            </Button>
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
  );
};

export default ConfirmDialogHost;
