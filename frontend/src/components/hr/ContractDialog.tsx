import React, { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Add16Regular, Delete16Regular } from '@fluentui/react-icons';
import { DateField, SelectField } from '@/components/fluent/fields';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import MoneyField from '@/components/fees/MoneyField';
import { api, type ContractKind, type StaffContract } from '@/integrations/api/client';
import { KINDS, money, readMoney } from './format';

interface ContractDialogProps {
  staffId: number;
  name: string;
  /** Set to change this one instead of adding. */
  contract?: StaffContract;
  /** The terms to start from when adding. */
  previous?: StaffContract;
  onClose: () => void;
  onSaved: () => void;
}

interface Item {
  key: number;
  sign: 'plus' | 'minus';
  label: string;
  amount: string;
}

const MOST_ITEMS = 20;

/** New terms from a day on, or a correction of these. */
const ContractDialog: React.FC<ContractDialogProps> = ({ staffId, name, contract, previous, onClose, onSaved }) => {
  const from = contract ?? previous;
  const [kind, setKind] = useState<ContractKind>(from?.kind ?? 'permanent');
  const [title, setTitle] = useState(from?.job_title ?? '');
  const [department, setDepartment] = useState(from?.department ?? '');
  const [start, setStart] = useState(contract?.starts_on ?? '');
  const [end, setEnd] = useState(contract?.ends_on ?? '');
  const [salary, setSalary] = useState(from ? String(from.basic_salary) : '');
  const [items, setItems] = useState<Item[]>(() =>
    (from?.pay_items ?? []).map((i, key) => ({ key, sign: i.amount < 0 ? 'minus' : 'plus', label: i.label, amount: String(Math.abs(i.amount)) })));
  const [note, setNote] = useState(contract?.note ?? '');
  const locked = contract?.was_paid ?? false;
  // MoneyField is for amounts above 0; somebody can also work without a salary
  const basic = salary.trim() === '0' ? 0 : readMoney(salary);
  const amounts = items.map((i) => ({ label: i.label.trim(), amount: (readMoney(i.amount) ?? 0) * (i.sign === 'minus' ? -1 : 1) }));
  const datesOk = start !== '' && (end === '' ? kind !== 'fixed_term' : end >= start);
  const ready = title.trim() !== '' && datesOk && basic !== null && amounts.every((i) => i.label && i.amount);
  const save = useMutation({
    mutationFn: async () => {
      const values = {
        kind, job_title: title.trim(), department: department.trim() || null, starts_on: start, ends_on: end || null,
        basic_salary: basic!, pay_items: amounts, note: note.trim() || null,
      };
      if (contract) await api.hr.changeContract(contract.id, values);
      else await api.hr.addContract(staffId, values);
    },
    onSuccess: onSaved,
  });
  const change = (key: number, values: Partial<Item>) => setItems((all) => all.map((i) => (i.key === key ? { ...i, ...values } : i)));
  const sum = (basic ?? 0) + amounts.reduce((total, i) => total + i.amount, 0);
  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-h-[90dvh] max-w-xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{contract ? 'Change contract' : previous ? 'New terms' : 'New contract'}</DialogTitle>
          <DialogDescription>
            {locked ? 'Salaries were already finished with this contract, so the start and the pay stay. For a raise, add new terms.'
              : contract ? `Contract of ${name}.`
                : previous ? 'A contract that still runs on the first day ends the day before.' : `What ${name} works as and earns.`}
          </DialogDescription>
        </DialogHeader>
        <form
          id="contract-form"
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (ready && !save.isPending) save.mutate();
          }}
        >
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="contract-title">Works as</Label>
              <Input id="contract-title" value={title} maxLength={100} placeholder="Lecturer" onChange={(e) => setTitle(e.target.value)} />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="contract-department">Department (optional)</Label>
              <Input id="contract-department" value={department} maxLength={100} onChange={(e) => setDepartment(e.target.value)} />
            </div>
            <div className="space-y-1.5 sm:col-span-2">
              <Label htmlFor="contract-kind">Kind</Label>
              <SelectField
                id="contract-kind" value={kind} disabled={locked} onChange={(v) => setKind(v as ContractKind)}
                options={Object.entries(KINDS).map(([value, label]) => ({ value, label }))}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="contract-start">First day</Label>
              <DateField id="contract-start" value={start} disabled={locked} onChange={setStart} />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="contract-end">{kind === 'fixed_term' ? 'Last day' : 'Last day (if known)'}</Label>
              <DateField id="contract-end" value={end} min={start || undefined} onChange={setEnd} />
            </div>
          </div>
          {locked ? <p className="text-body text-text-secondary">Pay a month: {money(sum)}</p> : (
            <fieldset className="space-y-3">
              <legend className="mb-1.5 text-body-strong text-text-primary">Pay a month</legend>
              <MoneyField id="contract-salary" label="Basic salary (Rs.)" value={salary} onChange={setSalary} allowZero />
              {items.map((i, n) => (
                <div key={i.key} className="grid grid-cols-[1fr_auto] gap-2 rounded-md border border-border-subtle p-2 sm:grid-cols-[8rem_1fr_8rem_auto]">
                  <SelectField
                    aria-label={`Item ${n + 1}: add or take off`} value={i.sign} onChange={(v) => change(i.key, { sign: v as Item['sign'] })}
                    options={[{ value: 'plus', label: 'Add' }, { value: 'minus', label: 'Take off' }]}
                  />
                  <Button
                    type="button" size="icon-sm" variant="ghost" className="sm:order-last" title="Remove" aria-label={`Remove item ${n + 1}`}
                    onClick={() => setItems((all) => all.filter((x) => x.key !== i.key))}
                  >
                    <Delete16Regular aria-hidden />
                  </Button>
                  <Input
                    aria-label={`Item ${n + 1}: what for`} className="col-span-2 sm:col-span-1" value={i.label} maxLength={100}
                    placeholder={i.sign === 'plus' ? 'Travel allowance' : 'Provident fund'} onChange={(e) => change(i.key, { label: e.target.value })}
                  />
                  <Input
                    aria-label={`Item ${n + 1}: amount in rupees`} className="col-span-2 tabular-nums sm:col-span-1" inputMode="decimal" value={i.amount} maxLength={15}
                    aria-invalid={i.amount.trim() !== '' && readMoney(i.amount) === null} placeholder="Amount" onChange={(e) => change(i.key, { amount: e.target.value })}
                  />
                </div>
              ))}
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Button
                  type="button" size="sm" variant="outline" disabled={items.length >= MOST_ITEMS}
                  onClick={() => setItems((all) => [...all, { key: Math.max(-1, ...all.map((x) => x.key)) + 1, sign: 'plus', label: '', amount: '' }])}
                >
                  <Add16Regular aria-hidden /> Allowance or deduction
                </Button>
                {basic !== null && <p role="status" className="text-body-strong tabular-nums text-text-primary">Paid out: {money(sum)}</p>}
              </div>
              <p className="text-caption text-text-muted">Cohort doesn't calculate tax. Enter tax and funds as amounts to take off.</p>
            </fieldset>
          )}
          <div className="space-y-1.5">
            <Label htmlFor="contract-note">Note for the office (optional)</Label>
            <Textarea id="contract-note" rows={2} value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} />
          </div>
          {save.isError && <p role="alert" className="text-body text-status-error">{save.error.message}</p>}
        </form>
        <DialogFooter className="gap-2">
          <Button variant="outline" disabled={save.isPending} onClick={onClose}>Cancel</Button>
          <Button type="submit" form="contract-form" disabled={!ready || save.isPending}>{contract ? 'Save' : 'Add contract'}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default ContractDialog;
