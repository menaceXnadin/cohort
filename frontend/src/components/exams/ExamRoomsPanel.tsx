import React, { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Add16Regular } from '@fluentui/react-icons';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { Checkbox, NumberField } from '@/components/fluent/fields';
import { useAuth } from '@/contexts/useAuth';
import { useToast } from '@/hooks/use-toast';
import { api, type ExamRoom } from '@/integrations/api/client';
import { confirmDialog } from '@/lib/confirmDialog';
import { hasPermission } from '@/lib/permissions';

const RoomDialog: React.FC<{ room: ExamRoom | null; onClose: () => void; onSaved: () => void }> = ({ room, onClose, onSaved }) => {
  const { toast } = useToast();
  const [name, setName] = useState(room?.name ?? '');
  const [capacity, setCapacity] = useState<number | null>(room?.capacity ?? 30);
  const [active, setActive] = useState(room?.is_active ?? true);
  const valid = name.trim() !== '' && capacity !== null && Number.isInteger(capacity) && capacity >= 1 && capacity <= 2000;
  const save = useMutation({
    mutationFn: () => api.exams.saveRoom(room?.id ?? null, { name: name.trim(), capacity: capacity ?? 0, is_active: active }),
    onSuccess: () => {
      toast({ title: 'Room saved' });
      onSaved();
    },
    onError: (error: Error) => toast({ title: 'Not saved', description: error.message, variant: 'destructive' }),
  });
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{room ? 'Change room' : 'Add room'}</DialogTitle>
          <DialogDescription>Count the seats you use in exams, which is often fewer than in class.</DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="room-name">Name</Label>
            <Input id="room-name" maxLength={100} value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="room-capacity">Exam seats</Label>
            <NumberField id="room-capacity" min={1} max={2000} value={capacity} onChange={setCapacity} />
          </div>
          <Checkbox label="Can be chosen for exams" checked={active} onChange={(_, data) => setActive(data.checked === true)} />
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button disabled={!valid || save.isPending} onClick={() => save.mutate()}>Save</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

/** The rooms exams can take place in. */
const ExamRoomsPanel: React.FC = () => {
  const { user } = useAuth();
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState<ExamRoom | 'new' | null>(null);
  const mayChange = hasPermission(user, 'manage_exams');
  const query = useQuery({ queryKey: ['exams', 'rooms'], queryFn: () => api.exams.getRooms() });
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ['exams'] });
  const remove = useMutation({
    mutationFn: (id: number) => api.exams.deleteRoom(id),
    onSuccess: () => {
      toast({ title: 'Room deleted' });
      refresh();
    },
    onError: (error: Error) => toast({ title: 'Not deleted', description: error.message, variant: 'destructive' }),
  });
  const askRemove = async (room: ExamRoom) => {
    const go = await confirmDialog({
      title: `Delete ${room.name}?`, description: 'A room that exams use can only be turned off.', action: 'Delete', destructive: true,
    });
    if (go) remove.mutate(room.id);
  };

  if (query.isError) {
    return <ErrorState title="Couldn't load the rooms" message={query.error.message} onRetry={() => void query.refetch()} />;
  }
  const rooms = query.data;
  const seats = (rooms ?? []).filter((r) => r.is_active).reduce((sum, r) => sum + r.capacity, 0);
  return (
    <div className="space-y-4">
      {!rooms ? (
        <Skeleton className="h-64 w-full" />
      ) : rooms.length === 0 ? (
        <EmptyState
          title="No exam rooms yet"
          description="Add the rooms you use for exams and how many seats each has."
          actionLabel={mayChange ? 'Add room' : undefined}
          onAction={mayChange ? () => setOpen('new') : undefined}
        />
      ) : (
        <>
          <div className="flex items-center justify-between gap-3">
            <p className="text-body text-text-secondary">{seats} exam seats in {rooms.filter((r) => r.is_active).length} rooms</p>
            {mayChange && <Button onClick={() => setOpen('new')}><Add16Regular aria-hidden /> Add room</Button>}
          </div>
          <Card className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Room</TableHead>
                  <TableHead className="text-right">Exam seats</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead><span className="sr-only">Actions</span></TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {rooms.map((r) => (
                  <TableRow key={r.id}>
                    <TableCell className="text-body-strong text-text-primary">{r.name}</TableCell>
                    <TableCell className="text-right tabular-nums">{r.capacity}</TableCell>
                    <TableCell><Badge variant={r.is_active ? 'success' : 'secondary'}>{r.is_active ? 'On' : 'Off'}</Badge></TableCell>
                    <TableCell className="text-right">
                      {mayChange && (
                        <>
                          <Button variant="ghost" size="sm" aria-label={`Change ${r.name}`} onClick={() => setOpen(r)}>Change</Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            aria-label={`Delete ${r.name}`}
                            disabled={remove.isPending}
                            onClick={() => void askRemove(r)}
                          >
                            Delete
                          </Button>
                        </>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </Card>
        </>
      )}
      {open && (
        <RoomDialog
          room={open === 'new' ? null : open}
          onClose={() => setOpen(null)}
          onSaved={() => {
            setOpen(null);
            refresh();
          }}
        />
      )}
    </div>
  );
};

export default ExamRoomsPanel;
