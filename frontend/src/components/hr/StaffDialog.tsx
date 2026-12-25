import React, { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { SelectField } from '@/components/fluent/fields';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { api, type StaffAccountOption, type StaffDetails, type StaffRecord } from '@/integrations/api/client';
import AccountSearch from './AccountSearch';

const FIELDS: { name: keyof StaffDetails; label: string; longest: number }[] = [
  { name: 'phone', label: 'Phone (optional)', longest: 20 },
  { name: 'home_address', label: 'Home address (optional)', longest: 300 },
  { name: 'emergency_contact', label: 'Whom to call in an emergency (optional)', longest: 300 },
  { name: 'pan_number', label: 'PAN (optional)', longest: 20 },
  { name: 'bank_name', label: 'Bank (optional)', longest: 100 },
  { name: 'bank_account', label: 'Account number (optional)', longest: 40 },
];

/** Add somebody who works here, or change their record. */
const StaffDialog: React.FC<{ staff?: StaffRecord; onClose: () => void; onSaved: (id: number) => void }> = ({ staff, onClose, onSaved }) => {
  const [who, setWho] = useState<'account' | 'name'>(staff && !staff.account ? 'name' : 'account');
  const [account, setAccount] = useState<StaffAccountOption | null>(null);
  const [name, setName] = useState(staff?.name ?? '');
  const [texts, setTexts] = useState<Record<keyof StaffDetails, string>>({
    number: staff?.number ?? '', phone: staff?.phone ?? '', home_address: staff?.home_address ?? '', emergency_contact: staff?.emergency_contact ?? '',
    pan_number: staff?.pan_number ?? '', bank_name: staff?.bank_name ?? '', bank_account: staff?.bank_account ?? '',
  });
  const set = (field: keyof StaffDetails, value: string) => setTexts((t) => ({ ...t, [field]: value }));
  const ready = texts.number.trim() !== '' && (who === 'name' ? name.trim() !== '' : !!staff || !!account);
  const save = useMutation({
    mutationFn: async () => {
      const details = {
        ...(Object.fromEntries(FIELDS.map((f) => [f.name, texts[f.name].trim() || null])) as Omit<StaffDetails, 'number'>),
        number: texts.number.trim(), full_name: who === 'name' ? name.trim() : null,
      };
      if (!staff) return (await api.hr.add({ ...details, user_id: who === 'account' ? account!.user_id : null })).id;
      await api.hr.change(staff.id, details);
      return staff.id;
    },
    onSuccess: onSaved,
  });
  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-h-[90dvh] max-w-lg overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{staff ? `Change ${staff.name}` : 'Add a person'}</DialogTitle>
          <DialogDescription>
            {staff?.account ? 'The name and email come from their account.' : 'Anybody who works here, with or without an account in Cohort.'}
          </DialogDescription>
        </DialogHeader>
        <form
          id="staff-form"
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (ready && !save.isPending) save.mutate();
          }}
        >
          {!staff && (
            <div className="space-y-1.5">
              <Label htmlFor="staff-who">Who</Label>
              <SelectField
                id="staff-who" value={who} onChange={(v) => setWho(v as typeof who)}
                options={[{ value: 'account', label: 'A teacher or administrator' }, { value: 'name', label: 'Somebody without an account' }]}
              />
            </div>
          )}
          {who === 'name' ? (
            <div className="space-y-1.5">
              <Label htmlFor="staff-name">Name</Label>
              <Input id="staff-name" value={name} maxLength={255} autoComplete="off" onChange={(e) => setName(e.target.value)} />
            </div>
          ) : !staff && (
            <div className="space-y-1.5">
              <Label htmlFor="staff-account">Account</Label>
              <AccountSearch
                id="staff-account" value={account}
                onChange={(a) => {
                  setAccount(a);
                  if (a) setTexts((t) => ({ ...t, number: a.number ?? t.number, phone: a.phone ?? t.phone }));
                }}
              />
            </div>
          )}
          <div className="space-y-1.5">
            <Label htmlFor="staff-number">Staff number</Label>
            <Input id="staff-number" value={texts.number} maxLength={32} autoComplete="off" onChange={(e) => set('number', e.target.value)} />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            {FIELDS.map(({ name: field, label, longest }) => (
              <div key={field} className={field === 'home_address' || field === 'emergency_contact' ? 'space-y-1.5 sm:col-span-2' : 'space-y-1.5'}>
                <Label htmlFor={`staff-${field}`}>{label}</Label>
                <Input id={`staff-${field}`} value={texts[field]} maxLength={longest} autoComplete="off" onChange={(e) => set(field, e.target.value)} />
              </div>
            ))}
          </div>
          {save.isError && <p role="alert" className="text-body text-status-error">{save.error.message}</p>}
        </form>
        <DialogFooter className="gap-2">
          <Button variant="outline" disabled={save.isPending} onClick={onClose}>Cancel</Button>
          <Button type="submit" form="staff-form" disabled={!ready || save.isPending}>{staff ? 'Save' : 'Add'}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default StaffDialog;
