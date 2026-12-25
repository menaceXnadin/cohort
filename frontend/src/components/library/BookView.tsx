import React, { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft16Regular, Delete16Regular } from '@fluentui/react-icons';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { ErrorState } from '@/components/feedback/ErrorState';
import { useToast } from '@/hooks/use-toast';
import { api, type BookCopy } from '@/integrations/api/client';
import { confirmDialog } from '@/lib/confirmDialog';
import BookDialog from './BookDialog';
import CopiesDialog from './CopiesDialog';
import { addedCopies, day, money } from './format';

const CopyState: React.FC<{ copy: BookCopy }> = ({ copy }) =>
  copy.status === 'lost' ? <Badge variant="destructive">Lost</Badge>
    : copy.status === 'withdrawn' ? <Badge variant="secondary">Withdrawn</Badge>
      : copy.lent ? <Badge variant="warning">Lent</Badge>
        : <Badge variant="success">In</Badge>;

/** One book with its copies, for the office. */
const BookView: React.FC<{ bookId: number; onBack: () => void }> = ({ bookId, onBack }) => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState<'change' | 'copies' | null>(null);
  const query = useQuery({ queryKey: ['library', 'book', bookId], queryFn: () => api.library.getBook(bookId) });
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ['library'] });
  const failed = (error: Error) => toast({ title: "That didn't work", description: error.message, variant: 'destructive' });
  const status = useMutation({
    mutationFn: ({ copy, to }: { copy: BookCopy; to: BookCopy['status'] }) => api.library.setCopyStatus(copy.id, to),
    onError: failed,
    onSettled: refresh,
  });
  const removeCopy = useMutation({ mutationFn: (copy: BookCopy) => api.library.removeCopy(copy.id), onError: failed, onSettled: refresh });
  const remove = useMutation({
    mutationFn: () => api.library.removeBook(bookId),
    onSuccess: () => {
      toast({ title: 'Book deleted' });
      onBack();
      void queryClient.invalidateQueries({ queryKey: ['library', 'books'] });
    },
    onError: failed,
  });
  const busy = status.isPending || removeCopy.isPending || remove.isPending;
  const withdraw = async (copy: BookCopy) => {
    const go = await confirmDialog({
      title: `Withdraw copy ${copy.number}?`, description: "It can't be lent any more. You can put it back later.", action: 'Withdraw',
    });
    if (go) status.mutate({ copy, to: 'withdrawn' });
  };
  const askRemoveCopy = async (copy: BookCopy) => {
    const go = await confirmDialog({
      title: `Delete copy ${copy.number}?`, description: 'For a number typed wrong. A copy that was ever lent stays on record.', action: 'Delete', destructive: true,
    });
    if (go) removeCopy.mutate(copy);
  };
  const askRemove = async () => {
    const go = await confirmDialog({
      title: `Delete "${query.data?.title}"?`, description: 'The book and its copies are deleted. A book that was ever lent stays on record.', action: 'Delete', destructive: true,
    });
    if (go) remove.mutate();
  };
  const b = query.data;
  const facts = b ? [
    ['ISBN', b.isbn], ['Publisher', b.publisher], ['Edition', b.edition], ['Year', b.published_year],
    ['Category', b.category], ['Shelf', b.shelf], ['Price', b.price === null ? null : money(b.price)],
  ].filter(([, value]) => value) : [];
  return (
    <div className="space-y-4">
      <Button variant="ghost" size="sm" onClick={onBack}><ArrowLeft16Regular aria-hidden /> All books</Button>
      {query.isError ? (
        <ErrorState title="Couldn't load the book" message={query.error.message} onRetry={() => void query.refetch()} />
      ) : !b ? (
        <Skeleton className="h-64 w-full" />
      ) : (
        <>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <h1 className="break-words text-page-title text-text-primary">{b.title}</h1>
              <p className="break-words text-body text-text-muted">{b.authors}</p>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button variant="outline" disabled={busy} onClick={() => void askRemove()}>Delete</Button>
              <Button variant="outline" onClick={() => setOpen('change')}>Change</Button>
              <Button onClick={() => setOpen('copies')}>Add copies</Button>
            </div>
          </div>
          {facts.length > 0 && (
            <Card>
              <dl className="grid grid-cols-2 gap-4 p-5 sm:grid-cols-3 lg:grid-cols-4">
                {facts.map(([label, value]) => (
                  <div key={label}>
                    <dt className="text-caption text-text-muted">{label}</dt>
                    <dd className="break-words text-body text-text-primary">{value}</dd>
                  </div>
                ))}
              </dl>
            </Card>
          )}
          <Card className="overflow-hidden">
            <h2 className="border-b border-border-subtle px-5 py-3 text-subheading text-text-primary">Copies</h2>
            {b.copy_list.length === 0 ? (
              <p className="px-5 py-4 text-body text-text-muted">No copies yet, so readers don't see this book.</p>
            ) : (
              <ul className="divide-y divide-border-subtle">
                {b.copy_list.map((copy) => (
                  <li key={copy.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3">
                    <div className="min-w-0 flex-1 basis-48">
                      <div className="flex flex-wrap items-center gap-2 text-body-strong tabular-nums text-text-primary">{copy.number} <CopyState copy={copy} /></div>
                      {copy.lent && <p className="text-caption text-text-muted">{copy.lent.to}, due {day(copy.lent.due_on)}</p>}
                    </div>
                    {!copy.lent && (
                      <div className="flex gap-1">
                        {copy.status === 'held' ? (
                          <>
                            <Button size="sm" variant="outline" disabled={busy} aria-label={`Withdraw copy ${copy.number}`} onClick={() => void withdraw(copy)}>Withdraw</Button>
                            <Button size="sm" variant="outline" disabled={busy} aria-label={`Record copy ${copy.number} as lost`} onClick={() => status.mutate({ copy, to: 'lost' })}>Lost</Button>
                          </>
                        ) : (
                          <Button size="sm" variant="outline" disabled={busy} aria-label={`Put copy ${copy.number} back`} onClick={() => status.mutate({ copy, to: 'held' })}>Put back</Button>
                        )}
                        <Button size="icon-sm" variant="ghost" disabled={busy} title="Delete" aria-label={`Delete copy ${copy.number}`} onClick={() => void askRemoveCopy(copy)}>
                          <Delete16Regular aria-hidden />
                        </Button>
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </Card>
          {open === 'change' && (
            <BookDialog
              book={b} onClose={() => setOpen(null)}
              onSaved={() => {
                toast({ title: 'Changes saved' });
                setOpen(null);
                refresh();
              }}
            />
          )}
          {open === 'copies' && (
            <CopiesDialog
              book={b} onClose={() => setOpen(null)}
              onSaved={(numbers) => {
                toast({ title: numbers.length === 1 ? 'Copy added' : `${numbers.length} copies added`, description: addedCopies(numbers) });
                setOpen(null);
                refresh();
              }}
            />
          )}
        </>
      )}
    </div>
  );
};

export default BookView;
