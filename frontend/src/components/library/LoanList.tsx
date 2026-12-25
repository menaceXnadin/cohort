import React, { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Badge } from '@/components/ui/badge';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { SelectField } from '@/components/fluent/fields';
import Pager from '@/components/leave/Pager';
import { useDebounced } from '@/hooks/useDebounced';
import { api } from '@/integrations/api/client';
import { about, countBooks, day, lateness } from './format';

const PAGE = 50;
const STATUSES = [{ value: 'open', label: 'Lent now' }, { value: 'overdue', label: 'Overdue' }, { value: 'closed', label: 'Returned or lost' }];
const NONE: Record<string, string> = { open: 'No books are lent', overdue: 'Nothing is overdue', closed: 'Nothing has been returned yet' };

/** Who has which book, and what came back. */
const LoanList: React.FC = () => {
  const [status, setStatus] = useState('open');
  const [typed, setTyped] = useState('');
  const [page, setPage] = useState(0);
  const search = useDebounced(typed.trim());
  const query = useQuery({
    queryKey: ['library', 'loans', status, search, page],
    queryFn: () => api.library.getLoans({ status, search: search || undefined, skip: page * PAGE, limit: PAGE }),
    // Loans of another status would be under the wrong heading
    placeholderData: (previous, query) => (query?.queryKey[2] === status ? previous : undefined),
  });
  const data = query.data;
  return (
    <div className="space-y-4">
      <Card className="grid gap-4 p-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="space-y-1.5">
          <Label htmlFor="loans-search">Person, title or copy number</Label>
          <Input
            id="loans-search" value={typed} maxLength={100}
            onChange={(e) => {
              setTyped(e.target.value);
              setPage(0);
            }}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="loans-status">Show</Label>
          <SelectField
            id="loans-status" value={status} options={STATUSES}
            onChange={(v) => {
              setStatus(v);
              setPage(0);
            }}
          />
        </div>
      </Card>
      {query.isError ? (
        <ErrorState title="Couldn't load the loans" message={query.error.message} onRetry={() => void query.refetch()} />
      ) : !data ? (
        <Skeleton className="h-64 w-full" />
      ) : (
        <>
          <p className="text-body tabular-nums text-text-secondary">
            {countBooks(data.open)} lent{data.overdue > 0 && <>, of which <span className="font-semibold text-status-error">{data.overdue.toLocaleString()}</span> overdue</>}.
          </p>
          {data.loans.length === 0 ? (
            <EmptyState isFiltered={search !== ''} title={search ? 'No loans match' : NONE[status]} description={search ? 'Try another word.' : undefined} />
          ) : (
            <Card className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Book</TableHead>
                    <TableHead>Borrower</TableHead>
                    <TableHead>Lent</TableHead>
                    <TableHead>{status === 'closed' ? 'Closed' : 'Due'}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {data.loans.map((l) => (
                    <TableRow key={l.id}>
                      <TableCell className="min-w-48">
                        <p className="break-words text-body-strong text-text-primary">{l.title}</p>
                        <p className="text-caption text-text-muted">Copy {l.number}</p>
                      </TableCell>
                      <TableCell className="min-w-40">
                        <div className="flex flex-wrap items-center gap-2 text-text-primary">{l.borrower.name} {!l.borrower.is_here && <Badge variant="secondary">Left</Badge>}</div>
                        <p className="text-caption text-text-muted">{l.borrower.number} · {about(l.borrower)}</p>
                      </TableCell>
                      <TableCell className="whitespace-nowrap">{day(l.lent_on)}</TableCell>
                      <TableCell className="min-w-40">
                        <div className="flex flex-wrap items-center gap-2">{day(l.closed_on ?? l.due_on)} {l.outcome === 'lost' && <Badge variant="destructive">Lost</Badge>}</div>
                        {lateness(l) && <p className={l.closed_on ? 'text-caption text-text-muted' : 'text-caption text-status-error'}>{lateness(l)}</p>}
                        {l.note && <p className="break-words text-caption text-text-muted">{l.note}</p>}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </Card>
          )}
          <Pager page={page} size={PAGE} total={data.total} onChange={setPage} />
        </>
      )}
    </div>
  );
};

export default LoanList;
