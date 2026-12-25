import React, { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { api, type Book } from '@/integrations/api/client';
import CopyNumbers from './CopyNumbers';
import { readCopies, type CopiesValue } from './format';

/** More copies of a book the library already has. */
const CopiesDialog: React.FC<{ book: Book; onClose: () => void; onSaved: (numbers: string[]) => void }> = ({ book, onClose, onSaved }) => {
  const [copies, setCopies] = useState<CopiesValue>({ how: 'count', count: 1, text: '' });
  const wanted = readCopies(copies);
  const save = useMutation({ mutationFn: () => api.library.addCopies(book.id, wanted!), onSuccess: ({ numbers }) => onSaved(numbers) });
  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>Add copies</DialogTitle>
          <DialogDescription>{book.title}</DialogDescription>
        </DialogHeader>
        <CopyNumbers value={copies} onChange={setCopies} />
        {save.isError && <p role="alert" className="text-body text-status-error">{save.error.message}</p>}
        <DialogFooter className="gap-2">
          <Button variant="outline" disabled={save.isPending} onClick={onClose}>Cancel</Button>
          <Button disabled={!wanted || save.isPending} onClick={() => save.mutate()}>Add</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default CopiesDialog;
