import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient, keepPreviousData } from '@tanstack/react-query';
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
import { SelectField } from '@/components/fluent/fields';
import Pager from '@/components/leave/Pager';
import { useDebounced } from '@/hooks/useDebounced';
import { useToast } from '@/hooks/use-toast';
import { api } from '@/integrations/api/client';
import { confirmDialog } from '@/lib/confirmDialog';
import StaffDialog from './StaffDialog';
import { STATES, STATE_VARIANTS, count, period } from './format';

const PAGE = 50;
const ALL = '';
const SHOW = [
  { value: ALL, label: 'Everybody' },
  { value: 'working', label: 'Working now' },
  { value: 'ending', label: 'Contract ends within 60 days' },
  { value: 'starting', label: 'Starting later' },
  { value: 'no_contract', label: 'Without a contract' },
  { value: 'left', label: 'Left' },
];

const StaffList: React.FC<{ onOpen: (id: number) => void }> = ({ onOpen }) => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [typed, setTyped] = useState('');
  const [show, setShow] = useState(ALL);
  const [page, setPage] = useState(0);
  const [adding, setAdding] = useState(false);
  const search = useDebounced(typed.trim());
  const query = useQuery({
    queryKey: ['hr', 'list', show, search, page],
    queryFn: () => api.hr.getStaff({ show: show || undefined, search: search || undefined, skip: page * PAGE, limit: PAGE }),
    placeholderData: keepPreviousData,
  });
  const addTeachers = useMutation({
    mutationFn: () => api.hr.addTeachers(),
    onSuccess: ({ added }) => {
      toast({ title: `${count(added, 'teacher')} added`, description: 'Give them contracts to pay them.' });
      void queryClient.invalidateQueries({ queryKey: ['hr'] });
    },
    onError: (error: Error) => toast({ title: 'Not added', description: error.message, variant: 'destructive' }),
  });
  const data = query.data;
  const missing = data?.teachers_without_record ?? 0;
  const askTeachers = async () => {
    const go = await confirmDialog({
      title: `Add ${count(missing, 'teacher')}?`, description: 'Every active teacher without a staff record gets one, with the teacher ID as staff number.', action: 'Add',
    });
    if (go) addTeachers.mutate();
  };
  const filtered = search !== '' || show !== ALL;
  return (
    <div className="space-y-4">
      <Card className="grid gap-4 p-4 sm:grid-cols-2 lg:grid-cols-[1fr_1fr_auto] lg:items-end">
        <div className="space-y-1.5">
          <Label htmlFor="staff-search">Name, staff number, job or department</Label>
          <Input
            id="staff-search" value={typed} maxLength={100}
            onChange={(e) => {
              setTyped(e.target.value);
              setPage(0);
            }}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="staff-show">Show</Label>
          <SelectField
            id="staff-show" value={show} options={SHOW}
            onChange={(v) => {
              setShow(v);
              setPage(0);
            }}
          />
        </div>
        <div className="flex flex-wrap gap-2 sm:col-span-2 lg:col-span-1">
          {missing > 0 && (
            <Button variant="outline" disabled={addTeachers.isPending} onClick={() => void askTeachers()}>Add {count(missing, 'teacher')}</Button>
          )}
          <Button asChild variant="outline"><Link to="/app/staff/id-cards">ID cards</Link></Button>
          <Button onClick={() => setAdding(true)}><Add16Regular aria-hidden /> Add a person</Button>
        </div>
      </Card>
      {query.isError ? (
        <ErrorState title="Couldn't load the staff" message={query.error.message} onRetry={() => void query.refetch()} />
      ) : !data ? (
        <Skeleton className="h-64 w-full" />
      ) : data.staff.length === 0 ? (
        <EmptyState
          isFiltered={filtered} title={filtered ? 'Nobody matches' : 'No staff records yet'}
          description={filtered ? 'Try other words or filters.' : 'Add the teachers in one go, and others one by one.'}
        />
      ) : (
        <>
          <p className="text-body tabular-nums text-text-secondary">{data.total === 1 ? '1 person' : `${data.total.toLocaleString()} people`}.</p>
          <Card className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Name</TableHead>
                  <TableHead>Works as</TableHead>
                  <TableHead>Contract</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead><span className="sr-only">Actions</span></TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.staff.map((s) => (
                  <TableRow key={s.id}>
                    <TableCell className="min-w-40">
                      <p className="text-body-strong text-text-primary">{s.name}</p>
                      <p className="text-caption text-text-muted">{s.number}{s.account ? '' : ' · No account'}</p>
                    </TableCell>
                    <TableCell className="min-w-32">
                      <p>{s.job_title ?? '—'}</p>
                      {s.department && <p className="text-caption text-text-muted">{s.department}</p>}
                    </TableCell>
                    <TableCell className="min-w-32">{s.starts_on ? period(s.starts_on, s.ends_on) : '—'}</TableCell>
                    <TableCell>
                      <div className="flex flex-wrap gap-1">
                        <Badge variant={STATE_VARIANTS[s.state]}>{STATES[s.state]}</Badge>
                        {s.account === 'deactivated' && s.state !== 'left' && <Badge variant="warning">Account deactivated</Badge>}
                      </div>
                    </TableCell>
                    <TableCell className="text-right">
                      <Button size="sm" variant="outline" aria-label={`Open ${s.name}`} onClick={() => onOpen(s.id)}>Open</Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </Card>
          <Pager page={page} size={PAGE} total={data.total} onChange={setPage} />
        </>
      )}
      {adding && (
        <StaffDialog
          onClose={() => setAdding(false)}
          onSaved={(id) => {
            toast({ title: 'Person added', description: 'Now add their contract.' });
            void queryClient.invalidateQueries({ queryKey: ['hr'] });
            onOpen(id);
          }}
        />
      )}
    </div>
  );
};

export default StaffList;
