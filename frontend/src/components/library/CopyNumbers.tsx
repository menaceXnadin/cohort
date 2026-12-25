import React from 'react';
import { NumberField } from '@/components/fluent/fields';
import { Label } from '@/components/ui/label';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { Textarea } from '@/components/ui/textarea';
import { MOST, readCopies, type CopiesValue } from './format';

/** How many copies there are, or the numbers already on them. */
const CopyNumbers: React.FC<{ value: CopiesValue; onChange: (value: CopiesValue) => void }> = ({ value, onChange }) => {
  const wrong = value.how === 'numbers' && value.text.trim() !== '' && readCopies(value) === null;
  return (
    <fieldset className="space-y-3">
      <legend className="text-body-strong text-text-primary">Copies</legend>
      <RadioGroup value={value.how} onValueChange={(how) => onChange({ ...value, how: how as CopiesValue['how'] })} aria-label="Copy numbers">
        <div className="flex items-center gap-2">
          <RadioGroupItem id="copies-count" value="count" />
          <Label htmlFor="copies-count">Give them the next free numbers</Label>
        </div>
        <div className="flex items-center gap-2">
          <RadioGroupItem id="copies-numbers" value="numbers" />
          <Label htmlFor="copies-numbers">They already have numbers or barcodes</Label>
        </div>
      </RadioGroup>
      {value.how === 'count' ? (
        <div className="space-y-1.5">
          <Label htmlFor="copies-many">How many copies</Label>
          <NumberField id="copies-many" min={1} max={MOST} value={value.count} onChange={(count) => onChange({ ...value, count })} className="max-w-32" />
        </div>
      ) : (
        <div className="space-y-1.5">
          <Label htmlFor="copies-text">Numbers, one per line</Label>
          <Textarea
            id="copies-text" rows={4} value={value.text} aria-invalid={wrong} aria-describedby={wrong ? 'copies-error' : undefined}
            onChange={(e) => onChange({ ...value, text: e.target.value })}
          />
          {wrong && <p id="copies-error" className="text-caption text-status-error">Up to {MOST} numbers of letters, digits and . / - _</p>}
        </div>
      )}
    </fieldset>
  );
};

export default CopyNumbers;
