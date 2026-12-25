import React, { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { NumberField } from '@/components/fluent/fields';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import MoneyField from '@/components/fees/MoneyField';
import { readMoney } from '@/components/fees/format';
import { api, type Book, type BookValues } from '@/integrations/api/client';
import CopyNumbers from './CopyNumbers';
import { readCopies, type CopiesValue } from './format';

interface BookDialogProps {
  /** Set to change this one instead of adding. */
  book?: Book;
  onClose: () => void;
  onSaved: (bookId: number, numbers: string[]) => void;
}

const TEXTS = ['title', 'authors', 'isbn', 'publisher', 'edition', 'category', 'shelf'] as const;
type Texts = Record<(typeof TEXTS)[number], string>;

const BookDialog: React.FC<BookDialogProps> = ({ book, onClose, onSaved }) => {
  const [texts, setTexts] = useState(() => Object.fromEntries(TEXTS.map((name) => [name, book?.[name] ?? ''])) as Texts);
  const [year, setYear] = useState<number | null>(book?.published_year ?? null);
  const [price, setPrice] = useState(book?.price ? String(book.price) : '');
  const [copies, setCopies] = useState<CopiesValue>({ how: 'count', count: 1, text: '' });
  const wanted = readCopies(copies);
  const amount = price.trim() === '' ? null : readMoney(price);
  const save = useMutation({
    mutationFn: async () => {
      const values = {
        ...Object.fromEntries(TEXTS.map((name) => [name, texts[name].trim() || null])), published_year: year, price: amount,
      } as BookValues;
      if (!book) return api.library.addBook({ ...values, ...wanted });
      await api.library.changeBook(book.id, values);
      return { id: book.id, numbers: [] };
    },
    onSuccess: ({ id, numbers }) => onSaved(id, numbers),
  });
  const ready = !!texts.title.trim() && !!texts.authors.trim() && (price.trim() === '' || amount !== null) && (!!book || wanted !== null);
  const text = (name: keyof Texts, label: string, longest: number, hint?: string) => (
    <div className="space-y-1.5">
      <Label htmlFor={`book-${name}`}>{label}</Label>
      <Input
        id={`book-${name}`} value={texts[name]} maxLength={longest} placeholder={hint} autoComplete="off"
        onChange={(e) => setTexts((t) => ({ ...t, [name]: e.target.value }))}
      />
    </div>
  );
  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-h-[90dvh] max-w-lg overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{book ? 'Change book' : 'New book'}</DialogTitle>
          <DialogDescription>Only the title and the authors are needed.</DialogDescription>
        </DialogHeader>
        <form
          id="book-form"
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (ready && !save.isPending) save.mutate();
          }}
        >
          {text('title', 'Title', 300)}
          {text('authors', 'Authors', 300)}
          <div className="grid gap-4 sm:grid-cols-2">
            {text('isbn', 'ISBN', 20)}
            {text('publisher', 'Publisher', 200)}
            {text('edition', 'Edition', 50, '3rd edition')}
            <div className="space-y-1.5">
              <Label htmlFor="book-year">Year</Label>
              <NumberField id="book-year" min={1000} max={9999} value={year} onChange={setYear} />
            </div>
            {text('category', 'Category', 100, 'Computing')}
            {text('shelf', 'Shelf', 50, 'B-12')}
          </div>
          <div>
            <MoneyField id="book-price" label="Price (Rs.)" value={price} onChange={setPrice} />
            <p className="mt-1 text-caption text-text-muted">Suggested as the charge when a student loses a copy.</p>
          </div>
          {!book && <CopyNumbers value={copies} onChange={setCopies} />}
          {save.isError && <p role="alert" className="text-body text-status-error">{save.error.message}</p>}
        </form>
        <DialogFooter className="gap-2">
          <Button variant="outline" disabled={save.isPending} onClick={onClose}>Cancel</Button>
          <Button type="submit" form="book-form" disabled={!ready || save.isPending}>{save.isPending ? 'Saving…' : book ? 'Save' : 'Add book'}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default BookDialog;
