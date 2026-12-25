import React, { useState } from 'react';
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
import { SelectField } from '@/components/fluent/fields';
import LeaveReviewDialog from '@/components/leave/LeaveReviewDialog';
import Pager from '@/components/leave/Pager';
import { ROLES, LEAVE_STATUS_LABELS, LEAVE_STATUS_VARIANTS, LEAVE_TYPES, leaveDates, leaveDays } from '@/components/leave/format';
import { api } from '@/integrations/api/client';

const PAGE = 50;
const ALL = 'all';

/** Admin: leave requests of students and teachers. */
const LeavePage: React.FC = () => {
  const [filters, setFilters] = useState({ status: 'pending', role: ALL, search: '' });
  const [page, setPage] = useState(0);
  const [openId, setOpenId] = useState<number | null>(null);
  const query = useQuery({
    queryKey: ['leave', 'all', filters, page],
    queryFn: () =>
      api.leave.getAll({
        status: filters.status === ALL ? undefined : filters.status,
        role: filters.role === ALL ? undefined : filters.role,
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
  const waiting = filters.status === 'pending' && filters.role === ALL && !filters.search.trim();
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-page-title text-text-primary">Leave</h1>
        <p className="text-body text-text-muted">
          {!data ? 'Leave requests of students and teachers.'
            : data.pending === 0 ? 'No requests are waiting.'
              : data.pending === 1 ? '1 request is waiting for a decision.' : `${data.pending} requests are waiting for a decision.`}
        </p>
      </div>
      <Card className="grid gap-4 p-4 sm:grid-cols-3">
        <div className="space-y-1.5">
          <Label htmlFor="leave-status">Status</Label>
          <SelectField
            id="leave-status"
            value={filters.status}
            onChange={set('status')}
            options={[...Object.entries(LEAVE_STATUS_LABELS).map(([value, label]) => ({ value, label })), { value: ALL, label: 'Any status' }]}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="leave-role">Who</Label>
          <SelectField
            id="leave-role"
            value={filters.role}
            onChange={set('role')}
            options={[{ value: ALL, label: 'Everyone' }, { value: 'student', label: 'Students' }, { value: 'teacher', label: 'Teachers' }, { value: 'staff', label: 'Other staff' }]}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="leave-search">Name or ID</Label>
          <Input id="leave-search" value={filters.search} maxLength={100} onChange={(e) => set('search')(e.target.value)} />
        </div>
      </Card>
      {query.isError ? (
        <ErrorState title="Couldn't load the requests" message={query.error.message} onRetry={() => void query.refetch()} />
      ) : !data ? (
        <Skeleton className="h-64 w-full" />
      ) : data.requests.length === 0 ? (
        <EmptyState
          isFiltered={!waiting}
          title={waiting ? 'No requests waiting' : 'No requests match'}
          description={waiting ? 'New requests from students and teachers appear here.' : 'Try other filters.'}
        />
      ) : (
        <Card className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Person</TableHead>
                <TableHead>Faculty</TableHead>
                <TableHead>Leave</TableHead>
                <TableHead>Dates</TableHead>
                <TableHead>Status</TableHead>
                <TableHead><span className="sr-only">Actions</span></TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.requests.map((r) => (
                <TableRow key={r.id}>
                  <TableCell>
                    <p className="text-body-strong text-text-primary">{r.name}</p>
                    <p className="text-caption text-text-muted">{ROLES[r.role]} {r.code}</p>
                  </TableCell>
                  <TableCell>{r.faculty_name ?? '—'}{r.semester ? `, semester ${r.semester}` : ''}</TableCell>
                  <TableCell>{LEAVE_TYPES[r.leave_type]}</TableCell>
                  <TableCell className="tabular-nums">
                    <p>{leaveDates(r)}</p>
                    <p className="text-caption text-text-muted">{leaveDays(r.days)}</p>
                  </TableCell>
                  <TableCell><Badge variant={LEAVE_STATUS_VARIANTS[r.status]}>{LEAVE_STATUS_LABELS[r.status]}</Badge></TableCell>
                  <TableCell className="text-right">
                    <Button
                      variant="outline"
                      size="sm"
                      aria-label={`${r.status === 'pending' ? 'Review' : 'Open'} leave of ${r.name}, ${leaveDates(r)}`}
                      onClick={() => setOpenId(r.id)}
                    >
                      {r.status === 'pending' ? 'Review' : 'Open'}
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Card>
      )}
      {data && <Pager page={page} size={PAGE} total={data.total} onChange={setPage} />}
      {openId !== null && <LeaveReviewDialog key={openId} leaveId={openId} onClose={() => setOpenId(null)} />}
    </div>
  );
};

export default LeavePage;
