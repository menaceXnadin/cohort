import React, { useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Add16Regular } from '@fluentui/react-icons';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { Checkbox, SelectField } from '@/components/fluent/fields';
import Pager from '@/components/leave/Pager';
import { useDebounced } from '@/hooks/useDebounced';
import { api, type Book } from '@/integrations/api/client';

const PAGE = 50;
const ALL = '';

const Copies: React.FC<{ book: Book }> = ({ book }) =>
  book.copies === 0 ? <Badge variant="secondary">No copies</Badge>
    : book.available === 0 ? <Badge variant="warning">All lent</Badge>
      : <Badge variant="success">{book.available} of {book.copies} in</Badge>;

/** The books of the library. The office can open one and add new ones. */
const Catalogue: React.FC<{ onOpen?: (bookId: number) => void; onAdd?: () => void }> = ({ onOpen, onAdd }) => {
  const [typed, setTyped] = useState('');
  const [category, setCategory] = useState(ALL);
  const [available, setAvailable] = useState(false);
  const [page, setPage] = useState(0);
  const search = useDebounced(typed.trim());
  const query = useQuery({
    queryKey: ['library', 'books', { search, category, available }, page],
    queryFn: () => api.library.getBooks({
      search: search || undefined, category: category || undefined, available: available ? 'true' : undefined, skip: page * PAGE, limit: PAGE,
    }),
    placeholderData: keepPreviousData,
  });
  const data = query.data;
  const filtered = search !== '' || category !== ALL || available;
  const change = <T,>(set: (value: T) => void) => (value: T) => {
    set(value);
    setPage(0);
  };
  return (
    <div className="space-y-4">
      <Card className="grid gap-4 p-4 sm:grid-cols-2 lg:grid-cols-4 lg:items-end">
        <div className="space-y-1.5">
          <Label htmlFor="books-search">Title, author, ISBN or copy number</Label>
          <Input id="books-search" value={typed} maxLength={100} onChange={(e) => change(setTyped)(e.target.value)} />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="books-category">Category</Label>
          <SelectField
            id="books-category" value={category} onChange={change(setCategory)}
            options={[{ value: ALL, label: 'All categories' }, ...(data?.categories ?? []).map((c) => ({ value: c, label: c }))]}
          />
        </div>
        <Checkbox label="Only books that are in" checked={available} onChange={(_, d) => change(setAvailable)(d.checked === true)} />
        {onAdd && <Button className="lg:justify-self-end" onClick={onAdd}><Add16Regular aria-hidden /> New book</Button>}
      </Card>
      {query.isError ? (
        <ErrorState title="Couldn't load the books" message={query.error.message} onRetry={() => void query.refetch()} />
      ) : !data ? (
        <Skeleton className="h-64 w-full" />
      ) : data.books.length === 0 ? (
        <EmptyState
          isFiltered={filtered}
          title={filtered ? 'No books match' : 'No books yet'}
          description={filtered ? 'Try other words or filters.' : onAdd ? 'Add the first book and how many copies there are.' : 'The library has no books in the catalogue yet.'}
        />
      ) : (
        <>
          <Card className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Book</TableHead>
                  <TableHead>Copies</TableHead>
                  <TableHead>Shelf</TableHead>
                  <TableHead>Category</TableHead>
                  {onOpen && <TableHead><span className="sr-only">Open</span></TableHead>}
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.books.map((b) => (
                  <TableRow key={b.id}>
                    <TableCell className="min-w-48">
                      <p className="break-words text-body-strong text-text-primary">{b.title}</p>
                      <p className="break-words text-caption text-text-muted">{[b.authors, b.edition, b.published_year].filter(Boolean).join(', ')}</p>
                    </TableCell>
                    <TableCell className="whitespace-nowrap"><Copies book={b} /></TableCell>
                    <TableCell className="whitespace-nowrap">{b.shelf ?? '—'}</TableCell>
                    <TableCell>{b.category ?? '—'}</TableCell>
                    {onOpen && (
                      <TableCell className="text-right">
                        <Button size="sm" variant="outline" aria-label={`Open ${b.title}`} onClick={() => onOpen(b.id)}>Open</Button>
                      </TableCell>
                    )}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </Card>
          <Pager page={page} size={PAGE} total={data.total} onChange={setPage} />
        </>
      )}
    </div>
  );
};

export default Catalogue;
