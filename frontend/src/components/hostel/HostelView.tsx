import React, { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft16Regular, Delete16Regular, Edit16Regular } from '@fluentui/react-icons';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { Checkbox } from '@/components/fluent/fields';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { useToast } from '@/hooks/use-toast';
import { api, type HostelRoom } from '@/integrations/api/client';
import { confirmDialog } from '@/lib/confirmDialog';
import HostelDialog from './HostelDialog';
import PlaceDialog from './PlaceDialog';
import RoomDialog from './RoomDialog';
import { RESIDENTS, count, freeBeds, money } from './format';

type Open = { kind: 'hostel' | 'rooms' } | { kind: 'room' | 'place'; room: HostelRoom };

/** One hostel: its rooms and who lives in them. */
const HostelView: React.FC<{ hostelId: number; onBack: () => void; onResidents: () => void }> = ({ hostelId, onBack, onResidents }) => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState<Open | null>(null);
  const [onlyFree, setOnlyFree] = useState(false);
  const query = useQuery({ queryKey: ['hostel', 'one', hostelId], queryFn: () => api.hostel.get(hostelId) });
  const close = () => setOpen(null);
  const done = (title: string) => {
    toast({ title });
    close();
    void queryClient.invalidateQueries({ queryKey: ['hostel'] });
  };
  const failed = (error: Error) => toast({ title: 'Not deleted', description: error.message, variant: 'destructive' });
  const removeRoom = useMutation({ mutationFn: (room: HostelRoom) => api.hostel.removeRoom(room.id), onSuccess: () => done('Room deleted'), onError: failed });
  const remove = useMutation({
    mutationFn: () => api.hostel.remove(hostelId),
    onSuccess: () => {
      toast({ title: 'Hostel deleted' });
      onBack();
      void queryClient.invalidateQueries({ queryKey: ['hostel', 'list'] });
    },
    onError: failed,
  });
  const askRemoveRoom = async (room: HostelRoom) => {
    const go = await confirmDialog({
      title: `Delete room ${room.number}?`, description: 'Only possible while nobody has ever lived in it.', action: 'Delete', destructive: true,
    });
    if (go) removeRoom.mutate(room);
  };
  const askRemove = async () => {
    const go = await confirmDialog({ title: `Delete ${query.data?.name}?`, description: 'It has no rooms.', action: 'Delete', destructive: true });
    if (go) remove.mutate();
  };
  const h = query.data;
  const rooms = (h?.room_list ?? []).filter((r) => !onlyFree || freeBeds(r) > 0);
  const free = (h?.room_list ?? []).reduce((sum, r) => sum + freeBeds(r), 0);
  return (
    <div className="space-y-4">
      <Button variant="ghost" size="sm" onClick={onBack}><ArrowLeft16Regular aria-hidden /> All hostels</Button>
      {query.isError ? (
        <ErrorState title="Couldn't load the hostel" message={query.error.message} onRetry={() => void query.refetch()} />
      ) : !h ? (
        <Skeleton className="h-64 w-full" />
      ) : (
        <>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <h1 className="break-words text-page-title text-text-primary">{h.name}</h1>
              <p className="break-words text-body text-text-muted">
                {[RESIDENTS[h.residents], h.address, h.warden_name && `Warden ${h.warden_name}`, h.warden_phone].filter(Boolean).join(' · ')}
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              {h.room_list.length === 0 && <Button variant="outline" disabled={remove.isPending} onClick={() => void askRemove()}>Delete</Button>}
              <Button variant="outline" onClick={() => setOpen({ kind: 'hostel' })}>Change</Button>
              {h.room_list.length > 0 && <Button variant="outline" onClick={onResidents}>Residents</Button>}
              <Button onClick={() => setOpen({ kind: 'rooms' })}>Add rooms</Button>
            </div>
          </div>
          {h.room_list.length === 0 ? (
            <EmptyState title="No rooms yet" description="Add the rooms with their beds and what they cost." />
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <p className="text-body tabular-nums text-text-secondary">{count(h.room_list.length, 'room')}, {count(free, 'free bed')}.</p>
                <Checkbox label="Only rooms with a free bed" checked={onlyFree} onChange={(_, d) => setOnlyFree(d.checked === true)} />
              </div>
              {rooms.length === 0 ? <EmptyState isFiltered title="Every bed is taken" /> : (
                <Card className="overflow-x-auto">
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>Room</TableHead>
                        <TableHead>Beds</TableHead>
                        <TableHead>Residents</TableHead>
                        <TableHead className="text-right">Fee a month</TableHead>
                        <TableHead><span className="sr-only">Actions</span></TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {rooms.map((r) => (
                        <TableRow key={r.id}>
                          <TableCell className="whitespace-nowrap">
                            <p className="text-body-strong text-text-primary">{r.number}</p>
                            {r.floor && <p className="text-caption text-text-muted">Floor {r.floor}</p>}
                          </TableCell>
                          <TableCell className="whitespace-nowrap tabular-nums">
                            {!r.in_use ? <Badge variant="secondary">Out of use</Badge>
                              : freeBeds(r) > 0 ? <Badge variant="success">{freeBeds(r)} of {r.beds} free</Badge>
                                : <Badge variant="outline">Full ({r.beds})</Badge>}
                          </TableCell>
                          <TableCell className="min-w-48 break-words">{r.residents.map((s) => s.name).join(', ') || '—'}</TableCell>
                          <TableCell className="whitespace-nowrap text-right tabular-nums">{r.monthly_fee ? money(r.monthly_fee) : 'None'}</TableCell>
                          <TableCell>
                            <div className="flex justify-end gap-1">
                              {freeBeds(r) > 0 && (
                                <Button size="sm" variant="outline" aria-label={`Give a place in room ${r.number}`} onClick={() => setOpen({ kind: 'place', room: r })}>Give a place</Button>
                              )}
                              <Button size="icon-sm" variant="ghost" title="Change" aria-label={`Change room ${r.number}`} onClick={() => setOpen({ kind: 'room', room: r })}>
                                <Edit16Regular aria-hidden />
                              </Button>
                              {r.residents.length === 0 && (
                                <Button size="icon-sm" variant="ghost" title="Delete" disabled={removeRoom.isPending} aria-label={`Delete room ${r.number}`} onClick={() => void askRemoveRoom(r)}>
                                  <Delete16Regular aria-hidden />
                                </Button>
                              )}
                            </div>
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </Card>
              )}
            </>
          )}
          {open?.kind === 'hostel' && <HostelDialog hostel={h} onClose={close} onSaved={() => done('Changes saved')} />}
          {open?.kind === 'rooms' && <RoomDialog hostelId={h.id} onClose={close} onSaved={(n) => done(`${count(n, 'room')} added`)} />}
          {open?.kind === 'room' && <RoomDialog hostelId={h.id} room={open.room} onClose={close} onSaved={() => done('Changes saved')} />}
          {open?.kind === 'place' && <PlaceDialog start={{ hostelId: h.id, roomId: open.room.id }} onClose={close} onSaved={done} />}
        </>
      )}
    </div>
  );
};

export default HostelView;
