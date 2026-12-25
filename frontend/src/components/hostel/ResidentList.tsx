import React, { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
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
import { api, type HostelResident } from '@/integrations/api/client';
import MoveOutDialog from './MoveOutDialog';
import PlaceDialog from './PlaceDialog';
import { count, day } from './format';

const PAGE = 50;
const ALL = '';

type Open = { kind: 'place' } | { kind: 'move' | 'out'; stay: HostelResident };

/** Who lives where, and who did. Places are given, changed and ended here. */
const ResidentList: React.FC<{ hostelId: string; onHostel: (id: string) => void }> = ({ hostelId, onHostel }) => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [typed, setTyped] = useState('');
  const [status, setStatus] = useState('current');
  const [page, setPage] = useState(0);
  const [open, setOpen] = useState<Open | null>(null);
  const search = useDebounced(typed.trim());
  const hostels = useQuery({ queryKey: ['hostel', 'list'], queryFn: () => api.hostel.getAll() });
  const query = useQuery({
    queryKey: ['hostel', 'stays', status, hostelId, search, page],
    queryFn: () => api.hostel.getStays({ status, hostel_id: hostelId || undefined, search: search || undefined, skip: page * PAGE, limit: PAGE }),
    // Past places would be under the wrong heading
    placeholderData: (previous, old) => (old?.queryKey[2] === status ? previous : undefined),
  });
  const done = (title: string) => {
    toast({ title });
    setOpen(null);
    void queryClient.invalidateQueries({ queryKey: ['hostel'] });
  };
  const change = (set: (value: string) => void) => (value: string) => {
    set(value);
    setPage(0);
  };
  const data = query.data;
  const past = status === 'past';
  const filtered = search !== '' || hostelId !== ALL;
  return (
    <div className="space-y-4">
      <Card className="grid gap-4 p-4 sm:grid-cols-2 lg:grid-cols-4 lg:items-end">
        <div className="space-y-1.5">
          <Label htmlFor="stays-search">Name, student ID or room</Label>
          <Input id="stays-search" value={typed} maxLength={100} onChange={(e) => change(setTyped)(e.target.value)} />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="stays-hostel">Hostel</Label>
          <SelectField
            id="stays-hostel" value={hostelId} onChange={change(onHostel)}
            options={[{ value: ALL, label: 'All hostels' }, ...(hostels.data ?? []).map((h) => ({ value: h.id, label: h.name }))]}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="stays-status">Show</Label>
          <SelectField
            id="stays-status" value={status} onChange={change(setStatus)}
            options={[{ value: 'current', label: 'Have a place now' }, { value: 'past', label: 'Moved out' }]}
          />
        </div>
        <Button className="lg:justify-self-end" onClick={() => setOpen({ kind: 'place' })}><Add16Regular aria-hidden /> Give a place</Button>
      </Card>
      {query.isError ? (
        <ErrorState title="Couldn't load the residents" message={query.error.message} onRetry={() => void query.refetch()} />
      ) : !data ? (
        <Skeleton className="h-64 w-full" />
      ) : data.stays.length === 0 ? (
        <EmptyState
          isFiltered={filtered} title={filtered ? 'Nobody matches' : past ? 'Nobody has moved out yet' : 'Nobody has a place yet'}
          description={filtered ? 'Try other words or filters.' : past ? undefined : 'Give a student a place to see them here.'}
        />
      ) : (
        <>
          <p className="text-body tabular-nums text-text-secondary">{count(data.total, past ? 'past stay' : 'student')}.</p>
          <Card className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Student</TableHead>
                  <TableHead>Place</TableHead>
                  <TableHead>{past ? 'Stayed' : 'Since'}</TableHead>
                  {!past && <TableHead><span className="sr-only">Actions</span></TableHead>}
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.stays.map((s) => (
                  <TableRow key={s.id}>
                    <TableCell className="min-w-40">
                      <div className="flex flex-wrap items-center gap-2 text-body-strong text-text-primary">
                        {s.student.name} {!s.student.is_studying && <Badge variant={past ? 'secondary' : 'warning'}>Left the university</Badge>}
                      </div>
                      <p className="text-caption text-text-muted">{s.student.student_number} · {s.student.faculty_name ?? '—'}, semester {s.student.semester}</p>
                    </TableCell>
                    <TableCell className="min-w-32">{s.hostel_name}, room {s.room_number}</TableCell>
                    <TableCell className="whitespace-nowrap">
                      {past ? `${day(s.moved_in)} to ${day(s.moved_out!)}` : s.has_begun ? day(s.moved_in) : <Badge variant="outline">From {day(s.moved_in)}</Badge>}
                    </TableCell>
                    {!past && (
                      <TableCell>
                        <div className="flex justify-end gap-1">
                          <Button size="sm" variant="outline" aria-label={`Move ${s.student.name}`} onClick={() => setOpen({ kind: 'move', stay: s })}>Move</Button>
                          <Button size="sm" variant="outline" aria-label={`${s.has_begun ? 'Move out' : 'Cancel the place of'} ${s.student.name}`} onClick={() => setOpen({ kind: 'out', stay: s })}>
                            {s.has_begun ? 'Move out' : 'Cancel'}
                          </Button>
                        </div>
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
      {open?.kind === 'place' && <PlaceDialog start={hostelId ? { hostelId: Number(hostelId), roomId: null } : undefined} onClose={() => setOpen(null)} onSaved={done} />}
      {open?.kind === 'move' && <PlaceDialog stay={open.stay} onClose={() => setOpen(null)} onSaved={done} />}
      {open?.kind === 'out' && (
        <MoveOutDialog stay={open.stay} onClose={() => setOpen(null)} onSaved={() => done(open.stay.has_begun ? `${open.stay.student.name} moved out` : 'Place cancelled')} />
      )}
    </div>
  );
};

export default ResidentList;
