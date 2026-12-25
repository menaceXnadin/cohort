import React, { useState } from 'react';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Add16Regular, ArrowUndo16Regular, Delete16Regular, Edit16Regular } from '@fluentui/react-icons';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { SelectField } from '@/components/fluent/fields';
import Pager from '@/components/leave/Pager';
import { useToast } from '@/hooks/use-toast';
import { api, type ClassFee } from '@/integrations/api/client';
import type { Faculty } from '@/integrations/api/types';
import { confirmDialog } from '@/lib/confirmDialog';
import FeeDialog from './FeeDialog';
import ReasonDialog from './ReasonDialog';
import { countStudents, feeDay, money } from './format';

const PAGE = 50;
const ALL = 'all';

/** What each class of a term pays, and charging its students. */
const ClassFees: React.FC = () => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [filters, setFilters] = useState({ term: '', faculty: ALL, semester: ALL });
  const [page, setPage] = useState(0);
  const [editing, setEditing] = useState<{ fee?: ClassFee } | null>(null);
  const [undoing, setUndoing] = useState<ClassFee | null>(null);
  const faculties = useQuery<Faculty[]>({ queryKey: ['faculties'], queryFn: () => api.faculties.getAll() });
  const query = useQuery({
    queryKey: ['fees', 'classes', filters, page],
    queryFn: () =>
      api.fees.getAll({
        term_id: filters.term || undefined,
        faculty_id: filters.faculty === ALL ? undefined : filters.faculty,
        semester: filters.semester === ALL ? undefined : filters.semester,
        skip: page * PAGE,
        limit: PAGE,
      }),
    placeholderData: keepPreviousData,
  });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['fees'] });
  const charge = useMutation({
    mutationFn: (fee: ClassFee) => api.fees.charge(fee.id),
    onSuccess: ({ charged }) =>
      toast({ title: `${countStudents(charged)} charged`, description: charged ? 'They were notified.' : 'Everyone in the class was already charged.' }),
    onError: (error: Error) => toast({ title: 'Nobody was charged', description: error.message, variant: 'destructive' }),
    onSettled: () => void refresh(),
  });
  const remove = useMutation({
    mutationFn: (fee: ClassFee) => api.fees.remove(fee.id),
    onSuccess: () => toast({ title: 'Fee deleted' }),
    onError: (error: Error) => toast({ title: 'Not deleted', description: error.message, variant: 'destructive' }),
    onSettled: () => void refresh(),
  });
  const set = (name: keyof typeof filters) => (value: string) => {
    setFilters((f) => ({ ...f, [name]: value }));
    setPage(0);
  };
  const askCharge = async (fee: ClassFee) => {
    const go = await confirmDialog({
      title: `Charge ${countStudents(fee.to_charge ?? 0)}?`,
      description: `${fee.faculty_name}, semester ${fee.semester}: ${fee.name}, ${money(fee.amount)} each, due ${feeDay(fee.due_on)}. They are notified.`,
      action: 'Charge',
    });
    if (go) charge.mutate(fee);
  };
  const askRemove = async (fee: ClassFee) => {
    const go = await confirmDialog({
      title: `Delete "${fee.name}"?`, description: `${fee.faculty_name}, semester ${fee.semester}. Nobody is charged with it.`,
      action: 'Delete', destructive: true,
    });
    if (go) remove.mutate(fee);
  };

  if (query.isError) return <ErrorState title="Couldn't load the fees" message={query.error.message} onRetry={() => void query.refetch()} />;
  const data = query.data;
  const term = data?.terms.find((t) => t.id === data.term_id);
  const filtered = filters.faculty !== ALL || filters.semester !== ALL;
  const busy = charge.isPending || remove.isPending;
  return (
    <div className="space-y-4">
      <Card className="grid gap-4 p-4 sm:grid-cols-2 lg:grid-cols-4 lg:items-end">
        <div className="space-y-1.5">
          <Label htmlFor="fees-term">Term</Label>
          <SelectField
            id="fees-term" value={filters.term || data?.term_id} onChange={set('term')}
            options={(data?.terms ?? []).map((t) => ({ value: t.id, label: t.name }))}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="fees-faculty">Faculty</Label>
          <SelectField
            id="fees-faculty" value={filters.faculty} onChange={set('faculty')}
            options={[{ value: ALL, label: 'All faculties' }, ...(faculties.data ?? []).map((f) => ({ value: f.id, label: f.name }))]}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="fees-semester">Semester</Label>
          <SelectField
            id="fees-semester" value={filters.semester} onChange={set('semester')}
            options={[{ value: ALL, label: 'All semesters' }, ...Array.from({ length: 8 }, (_, i) => ({ value: i + 1, label: `Semester ${i + 1}` }))]}
          />
        </div>
        <Button className="lg:justify-self-end" disabled={!term || !faculties.data} onClick={() => setEditing({})}>
          <Add16Regular aria-hidden /> New fee
        </Button>
      </Card>
      {data?.starts_on && (
        <p className="rounded-md bg-surface-subtle px-5 py-2 text-body text-text-secondary">
          {term?.name} starts on {feeDay(data.starts_on)}. You can prepare its fees now, and charge the classes from that day.
        </p>
      )}
      {!data ? (
        <Skeleton className="h-64 w-full" />
      ) : data.fees.length === 0 ? (
        <EmptyState
          isFiltered={filtered}
          title={filtered ? 'No fees match' : 'No fees in this term'}
          description={filtered ? 'Try other filters.' : term ? 'Add a fee for one or many classes, then charge them.' : 'Create a term first.'}
        />
      ) : (
        <Card className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Class</TableHead>
                <TableHead>Fee</TableHead>
                <TableHead className="text-right">Amount</TableHead>
                <TableHead>Due</TableHead>
                <TableHead>Charged</TableHead>
                <TableHead><span className="sr-only">Actions</span></TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.fees.map((f) => {
                const label = `${f.name} of ${f.faculty_name}, semester ${f.semester}`;
                return (
                  <TableRow key={f.id}>
                    <TableCell>{f.faculty_name}, semester {f.semester}</TableCell>
                    <TableCell className="text-body-strong text-text-primary">{f.name}</TableCell>
                    <TableCell className="whitespace-nowrap text-right tabular-nums">{money(f.amount)}</TableCell>
                    <TableCell className="whitespace-nowrap">{feeDay(f.due_on)}</TableCell>
                    <TableCell className="tabular-nums">
                      <p>{f.charged ? countStudents(f.charged) : 'Nobody'}</p>
                      {!!f.to_charge && <p className="text-caption text-text-muted">{f.to_charge} not charged yet</p>}
                    </TableCell>
                    <TableCell>
                      <div className="flex justify-end gap-1">
                        {!!f.to_charge && (
                          <Button size="sm" variant="outline" disabled={busy} aria-label={`Charge ${label}`} onClick={() => void askCharge(f)}>
                            Charge
                          </Button>
                        )}
                        <Button size="icon-sm" variant="ghost" aria-label={`Change ${label}`} title="Change" onClick={() => setEditing({ fee: f })}>
                          <Edit16Regular aria-hidden />
                        </Button>
                        {f.charged > 0 ? (
                          <Button size="icon-sm" variant="ghost" aria-label={`Take back the charges of ${label}`} title="Take the charges back" onClick={() => setUndoing(f)}>
                            <ArrowUndo16Regular aria-hidden />
                          </Button>
                        ) : (
                          <Button size="icon-sm" variant="ghost" disabled={busy} aria-label={`Delete ${label}`} title="Delete" onClick={() => void askRemove(f)}>
                            <Delete16Regular aria-hidden />
                          </Button>
                        )}
                      </div>
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </Card>
      )}
      {data && <Pager page={page} size={PAGE} total={data.total} onChange={setPage} />}
      {editing && term && (
        <FeeDialog
          term={term}
          faculties={faculties.data ?? []}
          fee={editing.fee}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            void refresh();
          }}
        />
      )}
      {undoing && (
        <ReasonDialog
          title={`Take back "${undoing.name}"?`}
          description={`${countStudents(undoing.charged)} of ${undoing.faculty_name}, semester ${undoing.semester} will no longer owe ${money(undoing.amount)}. What they already paid stays on their account.`}
          action="Take the charges back"
          run={(reason) => api.fees.undoCharges(undoing.id, reason)}
          onClose={() => setUndoing(null)}
          onDone={() => {
            toast({ title: 'Charges taken back' });
            setUndoing(null);
            void refresh();
          }}
        />
      )}
    </div>
  );
};

export default ClassFees;
