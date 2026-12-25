import React from 'react';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { readMoney } from './format';

/** An amount in rupees. The caller reads it with `readMoney`. */
const MoneyField: React.FC<{ id: string; label: string; value: string; onChange: (value: string) => void; allowZero?: boolean }> = ({ id, label, value, onChange, allowZero }) => {
  const wrong = value.trim() !== '' && readMoney(value) === null && !(allowZero && value.trim() === '0');
  return (
    <div className="space-y-1.5">
      <Label htmlFor={id}>{label}</Label>
      <Input
        id={id} inputMode="decimal" autoComplete="off" className="tabular-nums" value={value} maxLength={15}
        aria-invalid={wrong} aria-describedby={wrong ? `${id}-error` : undefined} onChange={(e) => onChange(e.target.value)}
      />
      {wrong && <p id={`${id}-error`} className="text-caption text-status-error">Type an amount like 1250 or 1250.50.</p>}
    </div>
  );
};

export default MoneyField;
