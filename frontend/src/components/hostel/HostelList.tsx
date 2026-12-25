import React, { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Add16Regular } from '@fluentui/react-icons';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { useToast } from '@/hooks/use-toast';
import { api } from '@/integrations/api/client';
import HostelDialog from './HostelDialog';
import { RESIDENTS } from './format';

/** Every hostel and how full it is. */
const HostelList: React.FC<{ onOpen: (id: number) => void }> = ({ onOpen }) => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [adding, setAdding] = useState(false);
  const query = useQuery({ queryKey: ['hostel', 'list'], queryFn: () => api.hostel.getAll() });
  const hostels = query.data;
  return (
    <div className="space-y-4">
      <div className="flex justify-end">
        <Button onClick={() => setAdding(true)}><Add16Regular aria-hidden /> New hostel</Button>
      </div>
      {query.isError ? (
        <ErrorState title="Couldn't load the hostels" message={query.error.message} onRetry={() => void query.refetch()} />
      ) : !hostels ? (
        <Skeleton className="h-48 w-full" />
      ) : hostels.length === 0 ? (
        <EmptyState title="No hostels yet" description="Add a hostel, then its rooms. After that you can give students a place." />
      ) : (
        <Card className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Hostel</TableHead>
                <TableHead className="text-right">Free beds</TableHead>
                <TableHead className="text-right">Taken</TableHead>
                <TableHead className="text-right">Rooms</TableHead>
                <TableHead><span className="sr-only">Open</span></TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {hostels.map((h) => (
                <TableRow key={h.id}>
                  <TableCell className="min-w-40">
                    <p className="break-words text-body-strong text-text-primary">{h.name}</p>
                    <p className="text-caption text-text-muted">{RESIDENTS[h.residents]}{h.warden_name && ` · Warden ${h.warden_name}`}</p>
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{Math.max(h.beds - h.taken, 0)}</TableCell>
                  <TableCell className="whitespace-nowrap text-right tabular-nums">{h.taken} of {h.beds}</TableCell>
                  <TableCell className="text-right tabular-nums">{h.rooms}</TableCell>
                  <TableCell className="text-right">
                    <Button size="sm" variant="outline" aria-label={`Open ${h.name}`} onClick={() => onOpen(h.id)}>Open</Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Card>
      )}
      {adding && (
        <HostelDialog
          onClose={() => setAdding(false)}
          onSaved={(id) => {
            toast({ title: 'Hostel added', description: 'Now add its rooms.' });
            void queryClient.invalidateQueries({ queryKey: ['hostel'] });
            onOpen(id);
          }}
        />
      )}
    </div>
  );
};

export default HostelList;
