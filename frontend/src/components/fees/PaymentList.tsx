import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { DateField, SelectField } from '@/components/fluent/fields';
import Pager from '@/components/leave/Pager';
import { api } from '@/integrations/api/client';
import { METHODS, feeDay, money } from './format';

const PAGE = 50;
const ALL = 'all';

/** Money received between two days with its totals, to check against the cash box and the bank. Starts with today. */
const PaymentList: React.FC<{ onOpen: (studentId: number) => void }> = ({ onOpen }) => {
  const [filters, setFilters] = useState({ from: '', to: '', method: ALL, search: '' });
  const [page, setPage] = useState(0);
  const query = useQuery({
    queryKey: ['fees', 'payments', filters, page],
    queryFn: () =>
      api.fees.getPayments({
        from: filters.from || undefined,
        to: filters.to || undefined,
        method: filters.method === ALL ? undefined : filters.method,
        search: filters.search.trim() || undefined,
        skip: page * PAGE,
        limit: PAGE,
      }),
    placeholderData: keepPreviousData,
  });
  const set = (name: keyof typeof filters) => (value: string) => {
    setFilters((f) => ({ ...f, [name]: value }));
    setPage(0);
  };
  const data = query.data;
  return (
    <div className="space-y-4">
      <Card className="grid gap-4 p-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="space-y-1.5">
          <Label htmlFor="payments-from">From</Label>
          <DateField id="payments-from" value={filters.from || data?.from || ''} max={filters.to || data?.to} onChange={set('from')} required />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="payments-to">To</Label>
          <DateField id="payments-to" value={filters.to || data?.to || ''} min={filters.from || data?.from} onChange={set('to')} required />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="payments-method">How it was paid</Label>
          <SelectField
            id="payments-method" value={filters.method} onChange={set('method')}
            options={[{ value: ALL, label: 'Any way' }, ...Object.entries(METHODS).map(([value, label]) => ({ value, label }))]}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="payments-search">Receipt, name or ID</Label>
          <Input id="payments-search" value={filters.search} maxLength={100} onChange={(e) => set('search')(e.target.value)} />
        </div>
      </Card>
      {query.isError ? (
        <ErrorState title="Couldn't load the payments" message={query.error.message} onRetry={() => void query.refetch()} />
      ) : !data ? (
        <Skeleton className="h-64 w-full" />
      ) : data.payments.length === 0 ? (
        <EmptyState
          isFiltered
          title="No payments on these days"
          description="Choose other days. To record a payment, open the student's account."
        />
      ) : (
        <>
          <p className="text-body tabular-nums text-text-secondary">
            <span className="font-semibold text-text-primary">{money(data.amount)}</span> received
            {data.by_method.length > 1 && `: ${data.by_method.map((m) => `${METHODS[m.method].toLowerCase()} ${money(m.amount)}`).join(', ')}`}.
          </p>
          <Card className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Receipt</TableHead>
                  <TableHead>Student</TableHead>
                  <TableHead>Paid</TableHead>
                  <TableHead className="text-right">Amount</TableHead>
                  <TableHead><span className="sr-only">Actions</span></TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.payments.map((p) => (
                  <TableRow key={p.id}>
                    <TableCell>
                      <div className="flex items-center gap-2 tabular-nums">
                        {p.receipt_no} {p.cancelled && <Badge variant="secondary">Cancelled</Badge>}
                      </div>
                    </TableCell>
                    <TableCell>
                      <p className="text-body-strong text-text-primary">{p.name}</p>
                      <p className="text-caption text-text-muted">{p.student_number}</p>
                    </TableCell>
                    <TableCell>
                      <p>{feeDay(p.paid_on)}</p>
                      <p className="text-caption text-text-muted">{METHODS[p.method]}{p.reference ? ` (${p.reference})` : ''}</p>
                    </TableCell>
                    <TableCell className={`whitespace-nowrap text-right tabular-nums ${p.cancelled ? 'text-text-muted line-through' : ''}`}>{money(p.amount)}</TableCell>
                    <TableCell>
                      <div className="flex justify-end gap-1">
                        <Button size="sm" variant="outline" asChild>
                          <Link to={`/app/fees/receipts/${p.id}`} aria-label={`Open receipt ${p.receipt_no}`}>Receipt</Link>
                        </Button>
                        <Button size="sm" variant="ghost" aria-label={`Open the account of ${p.name}`} onClick={() => onOpen(p.student_id)}>Account</Button>
                      </div>
                    </TableCell>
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

export default PaymentList;
