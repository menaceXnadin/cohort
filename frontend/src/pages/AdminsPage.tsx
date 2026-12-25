import React, { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Add16Regular } from '@fluentui/react-icons';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Checkbox } from '@/components/ui/checkbox';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { ErrorState } from '@/components/feedback/ErrorState';
import SetupLinkDialog, { type NewAccount } from '@/components/students/SetupLinkDialog';
import { useAuth } from '@/contexts/useAuth';
import { useConfirmAddress } from '@/hooks/useConfirmAddress';
import { useToast } from '@/hooks/use-toast';
import { api, type AdminAccount } from '@/integrations/api/client';
import { PERMISSIONS } from '@/lib/permissions';

const ADMINS_KEY = ['admins'];

const permissionSummary = (names: string[]) => {
  if (names.length === PERMISSIONS.length) return 'Everything';
  if (names.length === 0) return 'View only';
  return PERMISSIONS.filter((p) => names.includes(p.name)).map((p) => p.label).join(', ');
};

const AdminDialog: React.FC<{ admin: AdminAccount | null; isSelf: boolean; onClose: () => void; onAdded: (account: NewAccount) => void }> = ({
  admin,
  isSelf,
  onClose,
  onAdded,
}) => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const confirmAddress = useConfirmAddress();
  const [name, setName] = useState(admin?.name ?? '');
  const [email, setEmail] = useState('');
  const [department, setDepartment] = useState(admin?.department ?? '');
  const [permissions, setPermissions] = useState<string[]>(admin?.permissions ?? []);

  const save = useMutation({
    mutationFn: async () => {
      const common = { name: name.trim(), department: department.trim(), permissions };
      if (admin) {
        await api.admins.update(admin.id, common);
        return null;
      }
      const made = await api.admins.create({ ...common, user: { email: email.trim(), full_name: common.name } });
      return { name: made.name, email: made.user.email, url: made.setup_url, expiresAt: made.link_expires_at };
    },
    onSuccess: (added) => {
      queryClient.invalidateQueries({ queryKey: ADMINS_KEY });
      onClose();
      if (added) onAdded(added);
      else toast({ title: 'Changes saved', description: name.trim() });
    },
  });

  const submit = async () => {
    if (admin || await confirmAddress(email, 'can sign in as this administrator')) save.mutate();
  };

  const toggle = (permission: string, on: boolean) =>
    setPermissions((current) => (on ? [...current, permission] : current.filter((p) => p !== permission)));

  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-xl">
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            void submit();
          }}
        >
          <DialogHeader>
            <DialogTitle>{admin ? `Edit ${admin.name}` : 'Add an administrator'}</DialogTitle>
            <DialogDescription>
              {admin
                ? 'Changes to permissions take effect right away.'
                : 'You get a link with which they choose their own password.'}
            </DialogDescription>
          </DialogHeader>

          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="admin-name">Full name</Label>
              <Input id="admin-name" required maxLength={255} value={name} onChange={(e) => setName(e.target.value)} />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="admin-department">Department (optional)</Label>
              <Input id="admin-department" value={department} onChange={(e) => setDepartment(e.target.value)} />
            </div>
            {!admin && (
              <>
                <div className="space-y-1.5">
                  <Label htmlFor="admin-email">Email</Label>
                  <Input
                    id="admin-email"
                    type="email"
                    required
                    autoComplete="off"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                  />
                </div>
              </>
            )}
          </div>

          <fieldset className="space-y-3" disabled={isSelf}>
            <legend className="text-body-strong text-text-primary">Can change</legend>
            <p className="text-caption text-text-muted">
              {isSelf
                ? "You can't change your own permissions. Another administrator can."
                : 'Every administrator can view the admin pages. Tick what this person may also change.'}
            </p>
            <div className="grid gap-3 sm:grid-cols-2">
              {PERMISSIONS.map(({ name: permission, label, description }) => (
                <div key={permission} className="flex items-start gap-2">
                  <Checkbox
                    id={`permission-${permission}`}
                    className="mt-0.5"
                    aria-describedby={`permission-${permission}-hint`}
                    disabled={isSelf}
                    checked={permissions.includes(permission)}
                    onCheckedChange={(checked) => toggle(permission, checked === true)}
                  />
                  <div>
                    <Label htmlFor={`permission-${permission}`}>{label}</Label>
                    <p id={`permission-${permission}-hint`} className="text-caption text-text-muted">
                      {description}
                    </p>
                  </div>
                </div>
              ))}
            </div>
          </fieldset>

          {save.isError && (
            <Alert variant="destructive">
              <AlertDescription>{save.error.message}</AlertDescription>
            </Alert>
          )}

          <DialogFooter>
            <Button type="button" variant="outline" disabled={save.isPending} onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={save.isPending || !name.trim()}>
              {save.isPending ? 'Saving…' : admin ? 'Save changes' : 'Add administrator'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
};

/** Admin page: who the administrators are and what each of them may change. */
const AdminsPage: React.FC = () => {
  const { user } = useAuth();
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState<AdminAccount | 'new' | null>(null);
  const [added, setAdded] = useState<NewAccount | null>(null);
  const [deactivating, setDeactivating] = useState<AdminAccount | null>(null);

  const { data: admins = [], isPending, isError, error, refetch } = useQuery({
    queryKey: ADMINS_KEY,
    queryFn: () => api.admins.list(),
  });

  const setActive = useMutation({
    mutationFn: ({ admin, active }: { admin: AdminAccount; active: boolean }) =>
      api.admins.update(admin.id, { is_active: active }),
    onSuccess: (_saved, { admin, active }) => {
      queryClient.invalidateQueries({ queryKey: ADMINS_KEY });
      toast({ title: active ? 'Administrator reactivated' : 'Administrator deactivated', description: admin.name });
    },
    onError: (err) => toast({ title: "Couldn't save", description: err.message, variant: 'destructive' }),
  });

  return (
    <div className="mx-auto w-full max-w-6xl space-y-4">
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-start">
        <div>
          <h1 className="text-page-title text-text-primary">Administrators</h1>
          <p className="mt-1 text-body text-text-muted">Who can use the admin pages, and what each person may change.</p>
        </div>
        <Button onClick={() => setEditing('new')}>
          <Add16Regular aria-hidden />
          Add administrator
        </Button>
      </div>

      {isPending ? (
        <Card className="space-y-3 p-4" aria-busy="true" aria-label="Loading administrators">
          {Array.from({ length: 4 }, (_, i) => (
            <Skeleton key={i} className="h-9 w-full" />
          ))}
        </Card>
      ) : isError ? (
        <ErrorState title="Couldn't load the administrators" message={error.message} onRetry={() => refetch()} />
      ) : (
        <Card className="overflow-hidden">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Name</TableHead>
                <TableHead>Email</TableHead>
                <TableHead>Can change</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {admins.map((admin) => {
                const isSelf = String(admin.user_id) === user?.id;
                const active = admin.user.is_active;
                return (
                  <TableRow key={admin.id}>
                    <TableCell>
                      <span className="text-text-primary">{admin.name}</span>
                      {isSelf && <span className="text-text-muted"> (you)</span>}
                      {admin.department && <p className="text-caption text-text-muted">{admin.department}</p>}
                    </TableCell>
                    <TableCell className="text-text-muted">{admin.user.email}</TableCell>
                    <TableCell className="max-w-xs text-text-muted">{permissionSummary(admin.permissions)}</TableCell>
                    <TableCell>
                      <Badge variant={active ? 'success' : 'secondary'}>{active ? 'Active' : 'Deactivated'}</Badge>
                    </TableCell>
                    <TableCell>
                      <div className="flex justify-end gap-1">
                        <Button variant="ghost" size="sm" aria-label={`Edit ${admin.name}`} onClick={() => setEditing(admin)}>
                          Edit
                        </Button>
                        {!isSelf && (
                          <Button
                            variant="ghost"
                            size="sm"
                            disabled={setActive.isPending}
                            aria-label={`${active ? 'Deactivate' : 'Reactivate'} ${admin.name}`}
                            onClick={() => (active ? setDeactivating(admin) : setActive.mutate({ admin, active: true }))}
                          >
                            {active ? 'Deactivate' : 'Reactivate'}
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

      {editing && (
        <AdminDialog
          admin={editing === 'new' ? null : editing}
          isSelf={editing !== 'new' && String(editing.user_id) === user?.id}
          onClose={() => setEditing(null)}
          onAdded={setAdded}
        />
      )}
      <SetupLinkDialog account={added} onClose={() => setAdded(null)} />

      <AlertDialog open={deactivating !== null} onOpenChange={(open) => !open && setDeactivating(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Deactivate {deactivating?.name}?</AlertDialogTitle>
            <AlertDialogDescription>
              They are signed out everywhere and can't sign in again until someone reactivates them. Their history is kept.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => deactivating && setActive.mutate({ admin: deactivating, active: false })}
            >
              Deactivate
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
};

export default AdminsPage;
