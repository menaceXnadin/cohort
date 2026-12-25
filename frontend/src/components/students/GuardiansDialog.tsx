import React, { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckmarkCircle20Filled, Copy16Regular } from '@fluentui/react-icons';
import { MessageBar } from '@/components/attendance-admin/shared';
import { ErrorState } from '@/components/feedback/ErrorState';
import { SelectField } from '@/components/fluent/fields';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { useToast } from '@/hooks/use-toast';
import { api, parseApiError, type Guardian, type GuardianRelation, type GuardianSetup } from '@/integrations/api/client';
import { confirmDialog } from '@/lib/confirmDialog';
import { RELATIONS, RELATION_OPTIONS } from './relations';

const NOBODY = { full_name: '', email: '', relation: '' as GuardianRelation | '' };

const SetupLink: React.FC<{ name: string; setup: GuardianSetup }> = ({ name, setup }) => {
  const { toast } = useToast();
  if (!setup.setup_url) {
    return (
      <MessageBar tone="success" icon={<CheckmarkCircle20Filled />}>
        {name} was added and signs in with the account they already have.
      </MessageBar>
    );
  }
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(setup.setup_url ?? '');
      toast({ title: 'Link copied' });
    } catch {
      toast({ title: "Couldn't copy the link", description: 'Select it and copy it yourself.', variant: 'destructive' });
    }
  };
  return (
    <MessageBar tone="success" icon={<CheckmarkCircle20Filled />}>
      <p>
        Give this link to {name}, and to nobody else. They choose their password with it
        {setup.link_expires_at && ` until ${new Date(setup.link_expires_at).toLocaleDateString('en-US', { month: 'long', day: 'numeric' })}`}. It is shown only now.
      </p>
      <div className="mt-2 flex gap-2">
        <Input readOnly aria-label="Link to choose a password" value={setup.setup_url} onFocus={(e) => e.target.select()} />
        <Button variant="outline" onClick={() => void copy()}><Copy16Regular aria-hidden /> Copy</Button>
      </div>
    </MessageBar>
  );
};

interface GuardiansDialogProps {
  student: { id: number; name: string };
  canChange: boolean;
  onClose: () => void;
}

/** Who may see a student's attendance, results and fees. */
const GuardiansDialog: React.FC<GuardiansDialogProps> = ({ student, canChange, onClose }) => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [form, setForm] = useState(NOBODY);
  const [made, setMade] = useState<{ name: string; setup: GuardianSetup } | null>(null);
  const query = useQuery({ queryKey: ['guardians', student.id], queryFn: () => api.guardians.getForStudent(student.id) });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['guardians', student.id] });

  const add = useMutation({
    mutationFn: ({ relation, useExisting }: { relation: GuardianRelation; useExisting: boolean }) =>
      api.guardians.add(student.id, { full_name: form.full_name.trim(), email: form.email.trim(), relation, use_existing: useExisting }),
    onSuccess: (setup) => {
      setMade({ name: form.full_name.trim(), setup });
      setForm(NOBODY);
      void refresh();
    },
  });
  const failed = (title: string) => (error: Error) => toast({ title, description: error.message, variant: 'destructive' });
  const newLink = useMutation({
    mutationFn: (g: Guardian) => api.guardians.newSetupLink(g.id),
    onSuccess: (setup, g) => setMade({ name: g.full_name, setup }),
    onError: failed("Couldn't make a link"),
  });
  const remove = useMutation({
    mutationFn: (g: Guardian) => api.guardians.remove(g.id),
    onSuccess: () => {
      setMade(null);
      void refresh();
    },
    onError: failed("Couldn't remove the guardian"),
  });
  const askRemove = async (g: Guardian) => {
    const sure = await confirmDialog({
      title: `Remove ${g.full_name}?`,
      description: `They can no longer see ${student.name}'s records. You can add them again later.`,
      action: 'Remove',
      destructive: true,
    });
    if (sure) remove.mutate(g);
  };

  const isKnown = add.isError && parseApiError(add.error).code === 'guardian_exists';
  const busy = add.isPending || newLink.isPending || remove.isPending;
  const ready = !!form.full_name.trim() && !!form.email.trim() && !!form.relation && !busy;
  const change = (values: Partial<typeof NOBODY>) => {
    setForm((f) => ({ ...f, ...values }));
    add.reset();
  };

  return (
    <Dialog open onOpenChange={(open) => !open && !busy && onClose()}>
      <DialogContent className="max-h-[90vh] max-w-xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Guardians of {student.name}</DialogTitle>
          <DialogDescription>
            They sign in with their own account and see {student.name}'s attendance, published results and fees. They can't change anything.
          </DialogDescription>
        </DialogHeader>
        {query.isError ? (
          <ErrorState title="Couldn't load the guardians" message={query.error.message} onRetry={() => void query.refetch()} />
        ) : !query.data ? (
          <Skeleton className="h-16 w-full" />
        ) : query.data.length === 0 ? (
          <p className="text-body text-text-muted">No guardians yet.</p>
        ) : (
          <ul className="divide-y divide-border-subtle rounded-md border border-border-subtle">
            {query.data.map((g) => (
              <li key={g.id} className="flex flex-wrap items-center gap-2 px-4 py-3">
                <div className="min-w-0 flex-1 basis-48">
                  <p className="break-words text-body-strong text-text-primary">{g.full_name}</p>
                  <p className="break-all text-caption text-text-muted">{RELATIONS[g.relation]} · {g.email}</p>
                </div>
                {canChange && (
                  <div className="flex gap-1">
                    <Button variant="outline" size="sm" disabled={busy} aria-label={`New password link for ${g.full_name}`} onClick={() => newLink.mutate(g)}>
                      New password link
                    </Button>
                    <Button variant="ghost" size="sm" disabled={busy} aria-label={`Remove ${g.full_name}`} onClick={() => void askRemove(g)}>
                      Remove
                    </Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
        {made && <SetupLink name={made.name} setup={made.setup} />}
        {canChange && (
          <form
            className="space-y-4 border-t border-border-subtle pt-4"
            onSubmit={(e) => {
              e.preventDefault();
              if (ready && form.relation) {
                setMade(null);
                add.mutate({ relation: form.relation, useExisting: isKnown });
              }
            }}
          >
            <h3 className="text-subheading text-text-primary">Add a guardian</h3>
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="guardian-name">Full name</Label>
                <Input id="guardian-name" value={form.full_name} maxLength={255} autoComplete="off" onChange={(e) => change({ full_name: e.target.value })} />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="guardian-relation">Relation to the student</Label>
                <SelectField
                  id="guardian-relation" value={form.relation} placeholder="Choose" options={RELATION_OPTIONS}
                  onChange={(relation) => change({ relation: relation as GuardianRelation })}
                />
              </div>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="guardian-email">Email</Label>
              <Input
                id="guardian-email" type="email" value={form.email} autoComplete="off" aria-describedby="guardian-email-hint"
                onChange={(e) => change({ email: e.target.value })}
              />
              <p id="guardian-email-hint" className="text-caption text-text-muted">They sign in with it. Check it with the student or the family first.</p>
            </div>
            {add.isError && (
              <p role="alert" className="text-body text-status-error">
                {add.error.message}{isKnown && ` Is this the same person? Then let them see ${student.name}'s records too.`}
              </p>
            )}
            <div className="flex justify-end">
              <Button type="submit" disabled={!ready}>{add.isPending ? 'Adding…' : isKnown ? 'Same person, add them' : 'Add guardian'}</Button>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
};

export default GuardiansDialog;
