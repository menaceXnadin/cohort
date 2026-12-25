import React, { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { SelectField } from '@/components/fluent/fields';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { api, type Hostel } from '@/integrations/api/client';
import { RESIDENTS } from './format';

/** Add a hostel, or change this one. */
const HostelDialog: React.FC<{ hostel?: Hostel; onClose: () => void; onSaved: (id: number) => void }> = ({ hostel, onClose, onSaved }) => {
  const [texts, setTexts] = useState({
    name: hostel?.name ?? '', address: hostel?.address ?? '', warden_name: hostel?.warden_name ?? '', warden_phone: hostel?.warden_phone ?? '',
  });
  const [residents, setResidents] = useState<Hostel['residents']>(hostel?.residents ?? 'everyone');
  const save = useMutation({
    mutationFn: () => api.hostel.save(hostel?.id ?? null, {
      name: texts.name.trim(), residents, address: texts.address.trim() || null,
      warden_name: texts.warden_name.trim() || null, warden_phone: texts.warden_phone.trim() || null,
    }),
    onSuccess: ({ id }) => onSaved(id),
  });
  const text = (name: keyof typeof texts, label: string, longest: number) => (
    <div className="space-y-1.5">
      <Label htmlFor={`hostel-${name}`}>{label}</Label>
      <Input
        id={`hostel-${name}`} value={texts[name]} maxLength={longest} autoComplete="off"
        onChange={(e) => setTexts((t) => ({ ...t, [name]: e.target.value }))}
      />
    </div>
  );
  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-h-[90dvh] max-w-md overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{hostel ? 'Change hostel' : 'New hostel'}</DialogTitle>
          <DialogDescription>Residents see the address and the warden.</DialogDescription>
        </DialogHeader>
        <form
          id="hostel-form"
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (texts.name.trim() && !save.isPending) save.mutate();
          }}
        >
          {text('name', 'Name', 100)}
          <div className="space-y-1.5">
            <Label htmlFor="hostel-residents">Who it is for</Label>
            <SelectField
              id="hostel-residents" value={residents} onChange={(v) => setResidents(v as Hostel['residents'])} aria-describedby="hostel-residents-hint"
              options={Object.entries(RESIDENTS).map(([value, label]) => ({ value, label }))}
            />
            <p id="hostel-residents-hint" className="text-caption text-text-muted">Only a reminder for the office: Cohort doesn't store students' gender.</p>
          </div>
          {text('address', 'Address (optional)', 300)}
          {text('warden_name', 'Warden (optional)', 255)}
          {text('warden_phone', "Warden's phone (optional)", 20)}
          {save.isError && <p role="alert" className="text-body text-status-error">{save.error.message}</p>}
        </form>
        <DialogFooter className="gap-2">
          <Button variant="outline" disabled={save.isPending} onClick={onClose}>Cancel</Button>
          <Button type="submit" form="hostel-form" disabled={!texts.name.trim() || save.isPending}>{hostel ? 'Save' : 'Add hostel'}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default HostelDialog;
