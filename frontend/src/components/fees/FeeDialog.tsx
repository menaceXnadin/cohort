import React, { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Checkbox, DateField } from '@/components/fluent/fields';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { useToast } from '@/hooks/use-toast';
import { api, type ClassFee } from '@/integrations/api/client';
import type { Faculty } from '@/integrations/api/types';
import MoneyField from './MoneyField';
import { countStudents, readMoney } from './format';

interface FeeDialogProps {
  term: { id: number; name: string };
  faculties: Faculty[];
  /** Set to change this one instead of adding. */
  fee?: ClassFee;
  onClose: () => void;
  onSaved: () => void;
}

const SEMESTERS = Array.from({ length: 8 }, (_, i) => i + 1);

interface ChoicesProps {
  legend: string;
  all: string;
  options: { value: number; label: string }[];
  chosen: number[];
  onChange: (chosen: number[]) => void;
}

/** Checkboxes with one on top for all of them. */
const Choices: React.FC<ChoicesProps> = ({ legend, all, options, chosen, onChange }) => (
  <fieldset className="space-y-1">
    <legend className="text-body-strong text-text-primary">{legend}</legend>
    <Checkbox
      label={all}
      checked={chosen.length === 0 ? false : chosen.length === options.length ? true : 'mixed'}
      onChange={(_, data) => onChange(data.checked === true ? options.map((o) => o.value) : [])}
    />
    <div className="grid max-h-48 overflow-y-auto rounded-md border border-border-subtle sm:grid-cols-2">
      {options.map((o) => (
        <Checkbox
          key={o.value}
          label={o.label}
          checked={chosen.includes(o.value)}
          onChange={(_, data) => onChange(data.checked === true ? [...chosen, o.value] : chosen.filter((v) => v !== o.value))}
        />
      ))}
    </div>
  </fieldset>
);

/** Add one fee to any number of classes, or change the fee of one. */
const FeeDialog: React.FC<FeeDialogProps> = ({ term, faculties, fee, onClose, onSaved }) => {
  const { toast } = useToast();
  const [name, setName] = useState(fee?.name ?? '');
  const [amount, setAmount] = useState(fee ? String(fee.amount) : '');
  const [dueOn, setDueOn] = useState(fee?.due_on ?? '');
  const [facultyIds, setFacultyIds] = useState<number[]>([]);
  const [semesters, setSemesters] = useState<number[]>([]);
  const charged = !!fee && fee.charged > 0;
  const value = readMoney(amount);
  const save = useMutation({
    mutationFn: async () => {
      const values = { name: name.trim(), amount: value ?? 0, due_on: dueOn };
      if (!fee) return (await api.fees.add({ ...values, term_id: term.id, faculty_ids: facultyIds, semesters })).added;
      await api.fees.change(fee.id, values);
      return 0;
    },
    onSuccess: (added) => {
      toast({
        title: fee ? 'Changes saved' : added === 1 ? 'Fee added to 1 class' : `Fee added to ${added} classes`,
        description: fee ? undefined : 'Students owe it once you charge the class.',
      });
      onSaved();
    },
  });
  const ready = !!name.trim() && value !== null && !!dueOn && (!!fee || (facultyIds.length > 0 && semesters.length > 0));
  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-h-[90dvh] max-w-lg overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{fee ? 'Change fee' : 'New fee'}</DialogTitle>
          <DialogDescription>
            {!fee ? `For classes of ${term.name}. Nobody owes it until you charge the class.`
              : charged ? `${countStudents(fee.charged)} already charged, so only the due date can change. They are told about it.`
                : `${fee.faculty_name}, semester ${fee.semester}, ${term.name}.`}
          </DialogDescription>
        </DialogHeader>
        <form
          id="fee-form"
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (ready && !save.isPending) save.mutate();
          }}
        >
          {!charged && (
            <>
              <div className="space-y-1.5">
                <Label htmlFor="fee-name">Name</Label>
                <Input id="fee-name" value={name} maxLength={100} placeholder="Tuition fee" onChange={(e) => setName(e.target.value)} />
              </div>
              <MoneyField id="fee-amount" label="Amount per student (Rs.)" value={amount} onChange={setAmount} />
            </>
          )}
          <div className="space-y-1.5">
            <Label htmlFor="fee-due">Due date</Label>
            <DateField id="fee-due" value={dueOn} onChange={setDueOn} required />
          </div>
          {!fee && (
            <>
              <Choices
                legend="Faculties" all="All faculties" chosen={facultyIds} onChange={setFacultyIds}
                options={faculties.map((f) => ({ value: Number(f.id), label: f.name }))}
              />
              <Choices
                legend="Semesters" all="All semesters" chosen={semesters} onChange={setSemesters}
                options={SEMESTERS.map((s) => ({ value: s, label: `Semester ${s}` }))}
              />
            </>
          )}
          {save.isError && <p role="alert" className="text-body text-status-error">{save.error.message}</p>}
        </form>
        <DialogFooter className="gap-2">
          <Button variant="outline" disabled={save.isPending} onClick={onClose}>Cancel</Button>
          <Button type="submit" form="fee-form" disabled={!ready || save.isPending}>{save.isPending ? 'Saving…' : fee ? 'Save' : 'Add fee'}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default FeeDialog;
