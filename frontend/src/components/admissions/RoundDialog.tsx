import React, { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ErrorCircle20Regular } from '@fluentui/react-icons';
import { MessageBar } from '@/components/attendance-admin/shared';
import { Checkbox, DateField, NumberField } from '@/components/fluent/fields';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { Textarea } from '@/components/ui/textarea';
import { api, type AdmissionRound } from '@/integrations/api/client';
import { confirmDialog } from '@/lib/confirmDialog';
import Field from './Field';

interface RoundDialogProps {
  round: AdmissionRound | null;
  onClose: () => void;
  onSaved: (id: number | null) => void;
}

/** Add, change or delete an admission round. */
const RoundDialog: React.FC<RoundDialogProps> = ({ round, onClose, onSaved }) => {
  const queryClient = useQueryClient();
  const [form, setForm] = useState({
    name: round?.name ?? '', opens_on: round?.opens_on ?? '', closes_on: round?.closes_on ?? '', starts_on: round?.starts_on ?? '',
    instructions: round?.instructions ?? '',
  });
  /** Chosen faculties with their seats; null = no limit. */
  const [places, setPlaces] = useState<Record<number, number | null>>(
    Object.fromEntries((round?.faculties ?? []).map((f) => [f.faculty_id, f.seats])),
  );
  const faculties = useQuery({ queryKey: ['faculties'], queryFn: () => api.faculties.getAll() });
  const done = (id: number | null) => {
    void queryClient.invalidateQueries({ queryKey: ['admissions'] });
    onSaved(id);
  };
  const save = useMutation({
    mutationFn: () =>
      api.admissions.saveRound(round?.id ?? null, {
        ...form,
        name: form.name.trim(),
        instructions: form.instructions.trim() || null,
        faculties: Object.entries(places).map(([id, seats]) => ({ faculty_id: Number(id), seats })),
      }),
    onSuccess: ({ id }) => done(id),
  });
  const remove = useMutation({ mutationFn: () => api.admissions.removeRound(round?.id ?? 0), onSuccess: () => done(null) });
  const busy = save.isPending || remove.isPending;
  const ready = !!form.name.trim() && !!form.opens_on && !!form.closes_on && !!form.starts_on && Object.keys(places).length > 0 && !busy;
  const set = (name: keyof typeof form) => (value: string) => setForm((f) => ({ ...f, [name]: value }));
  const applied = round ? Object.values(round.counts).some((n) => n > 0) : false;
  const askRemove = async () => {
    if (await confirmDialog({ title: `Delete ${round?.name}?`, description: 'Nobody has applied in it.', action: 'Delete', destructive: true })) remove.mutate();
  };
  const error = save.error ?? remove.error;
  return (
    <Dialog open onOpenChange={(open) => !open && !busy && onClose()}>
      <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{round ? `Change ${round.name}` : 'New admission round'}</DialogTitle>
          <DialogDescription>People can apply on the website from the first to the last day.</DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (ready) save.mutate();
          }}
        >
          <Field id="round-name" label="Name">
            <Input id="round-name" value={form.name} maxLength={100} placeholder="For example Autumn 2027" onChange={(e) => set('name')(e.target.value)} />
          </Field>
          <div className="grid gap-4 sm:grid-cols-3">
            <Field id="round-opens" label="First day to apply"><DateField id="round-opens" value={form.opens_on} onChange={set('opens_on')} /></Field>
            <Field id="round-closes" label="Last day to apply"><DateField id="round-closes" value={form.closes_on} min={form.opens_on} onChange={set('closes_on')} /></Field>
            <Field id="round-starts" label="Classes start"><DateField id="round-starts" value={form.starts_on} min={form.opens_on} onChange={set('starts_on')} /></Field>
          </div>
          <fieldset className="space-y-2">
            <legend className="text-body-strong text-text-primary">Faculties and seats</legend>
            <p className="text-caption text-text-muted">Leave the seats empty for no limit.</p>
            {!faculties.data ? (
              <Skeleton className="h-32 w-full" />
            ) : (
              <ul className="max-h-64 divide-y divide-border-subtle overflow-y-auto rounded-md border border-border-subtle">
                {faculties.data.map((f) => {
                  const id = Number(f.id);
                  const chosen = id in places;
                  return (
                    <li key={f.id} className="flex min-h-12 items-center gap-3 px-2">
                      <Checkbox
                        className="min-w-0 flex-1"
                        checked={chosen}
                        label={f.name}
                        onChange={(_, data) =>
                          setPlaces((p) => {
                            const { [id]: _seats, ...others } = p;
                            return data.checked ? { ...others, [id]: null } : others;
                          })}
                      />
                      {chosen && (
                        <NumberField className="w-28 shrink-0" aria-label={`Seats in ${f.name}`} placeholder="No limit" min={1} max={100000} value={places[id]} onChange={(seats) => setPlaces((p) => ({ ...p, [id]: seats }))} />
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </fieldset>
          <Field id="round-instructions" label="Text above the form (optional)">
            <Textarea id="round-instructions" value={form.instructions} maxLength={5000} placeholder="Requirements, documents to add, whom to ask" onChange={(e) => set('instructions')(e.target.value)} />
          </Field>
          {error && <MessageBar tone="error" icon={<ErrorCircle20Regular />}>{error.message}</MessageBar>}
          <DialogFooter className="gap-2">
            {round && !applied && <Button type="button" variant="ghost" className="sm:mr-auto" disabled={busy} onClick={() => void askRemove()}>Delete round</Button>}
            <Button type="button" variant="outline" disabled={busy} onClick={onClose}>Cancel</Button>
            <Button type="submit" disabled={!ready}>Save</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
};

export default RoundDialog;
