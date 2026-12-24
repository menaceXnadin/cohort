/**
 * Form controls from Fluent UI React, with the plain string/number values our forms use.
 * Use these instead of `<select>` and `<input type="date|time|number|color|checkbox">`.
 * They need `<FluentRoot>` above them (`AppShell` provides it).
 */
import React from 'react';
import { ColorSwatch, Dropdown, Option, SpinButton, SwatchPicker, type PositioningProps } from '@fluentui/react-components';
import { DatePicker as FluentDatePicker } from '@fluentui/react-datepicker-compat';
import { TimePicker as FluentTimePicker } from '@fluentui/react-timepicker-compat';
import { format, isValid, parse, parseISO } from 'date-fns';
import { cn } from '@/lib/utils';

export { Checkbox, Tooltip } from '@fluentui/react-components';

interface FieldProps {
  id?: string;
  disabled?: boolean;
  placeholder?: string;
  /** Sizes the field; it fills its container by default. */
  className?: string;
  'aria-label'?: string;
  'aria-invalid'?: boolean;
  'aria-describedby'?: string;
}

// Fluent gives its fields a 250px minimum width.
const fill = { minWidth: 0, width: '100%' };
const list = { style: { maxHeight: 320 } };
// Fluent would otherwise stretch a long list over the whole window.
const below: PositioningProps = { position: 'below', align: 'start', autoSize: 'width', fallbackPositions: ['above-start'] };

export interface SelectOption {
  value: string | number;
  label: string;
}

interface SelectFieldProps extends FieldProps {
  value: string | number | null | undefined;
  onChange: (value: string) => void;
  options: readonly SelectOption[];
}

export const SelectField: React.FC<SelectFieldProps> = ({ value, onChange, options, className, ...field }) => {
  const current = String(value ?? '');
  const selected = options.find((o) => String(o.value) === current);
  return (
    <div className={cn('w-full', className)}>
      <Dropdown
        {...field}
        style={fill}
        listbox={list}
        positioning={below}
        value={selected?.label ?? ''}
        selectedOptions={selected ? [current] : []}
        onOptionSelect={(_, data) => data.optionValue !== undefined && onChange(data.optionValue)}
      >
        {options.map((o) => (
          <Option key={o.value} value={String(o.value)}>{o.label}</Option>
        ))}
      </Dropdown>
    </div>
  );
};

interface DateFieldProps extends FieldProps {
  /** `YYYY-MM-DD`, or '' for no date. */
  value: string;
  onChange: (value: string) => void;
  min?: string;
  max?: string;
  /** Keeps the current date when the text is cleared. */
  required?: boolean;
}

const toDate = (iso?: string | null) => {
  const date = iso ? parseISO(iso.slice(0, 10)) : null;
  return date && isValid(date) ? date : null;
};
const showDate = (date?: Date) => (date ? format(date, 'MMM d, yyyy') : '');
const readDate = (text: string) => {
  const typed = text.trim();
  if (!typed) return null;
  const iso = parse(typed, 'yyyy-MM-dd', new Date());
  const date = isValid(iso) ? iso : new Date(typed);
  return isValid(date) ? date : null;
};

export const DateField: React.FC<DateFieldProps> = ({
  value, onChange, min, max, required, className, placeholder = 'Choose a date', ...field
}) => (
  <div className={cn('w-full', className)}>
    <FluentDatePicker
      {...field}
      style={fill}
      placeholder={placeholder}
      allowTextInput
      value={toDate(value)}
      minDate={toDate(min) ?? undefined}
      maxDate={toDate(max) ?? undefined}
      formatDate={showDate}
      parseDateFromString={readDate}
      onSelectDate={(date) => {
        if (date) onChange(format(date, 'yyyy-MM-dd'));
        else if (!required) onChange('');
      }}
    />
  </div>
);

interface TimeFieldProps extends FieldProps {
  /** `HH:MM` (24-hour), or '' for no time. */
  value: string;
  onChange: (value: string) => void;
}

const DAY = new Date(2000, 0, 1);
const toTime = (value: string) => {
  const time = parse((value ?? '').slice(0, 5), 'HH:mm', DAY);
  return isValid(time) ? time : null;
};

/** Pick a quarter hour from 06:00 to 22:00, or type any time. */
export const TimeField: React.FC<TimeFieldProps> = ({ value, onChange, className, placeholder = 'HH:MM', ...field }) => {
  const shown = (value ?? '').slice(0, 5);
  const [text, setText] = React.useState(shown);
  React.useEffect(() => setText(shown), [shown]);
  return (
    <div className={cn('w-full', className)}>
      <FluentTimePicker
        {...field}
        style={fill}
        listbox={list}
        positioning={below}
        placeholder={placeholder}
        freeform
        hourCycle="h23"
        startHour={6}
        endHour={22}
        increment={15}
        dateAnchor={DAY}
        selectedTime={toTime(value)}
        value={text}
        onInput={(e) => setText(e.currentTarget.value)}
        onTimeChange={(_, data) => {
          if (data.selectedTime) onChange(format(data.selectedTime, 'HH:mm'));
          else setText(shown);
        }}
      />
    </div>
  );
};

interface NumberFieldProps extends FieldProps {
  value: number | string | null | undefined;
  /** `null` when the field is emptied. Called when the entry is committed (arrows, Enter or leaving the field). */
  onChange: (value: number | null) => void;
  min?: number;
  max?: number;
  step?: number;
}

export const NumberField: React.FC<NumberFieldProps> = ({ value, onChange, className, ...field }) => {
  const number = value === '' || value == null || Number.isNaN(Number(value)) ? null : Number(value);
  return (
    <div className={cn('w-full', className)}>
      <SpinButton
        {...field}
        style={fill}
        value={number}
        displayValue={number === null ? '' : String(number)}
        onChange={(_, data) => {
          if (data.value !== undefined) onChange(data.value);
          else if (data.displayValue !== undefined) {
            const typed = data.displayValue.trim();
            if (!typed) onChange(null);
            else if (!Number.isNaN(Number(typed))) onChange(Number(typed));
          }
        }}
      />
    </div>
  );
};

// Saved with the event as data, so these are plain values rather than theme tokens.
const COLORS = [
  ['Blue', '#3B82F6'], ['Teal', '#0D9488'], ['Green', '#16A34A'], ['Yellow', '#CA8A04'],
  ['Orange', '#EA580C'], ['Red', '#DC2626'], ['Pink', '#DB2777'], ['Purple', '#7C3AED'],
];

export const ColorField: React.FC<{ value: string; onChange: (value: string) => void; 'aria-label': string }> = ({
  value, onChange, ...group
}) => {
  const current = value.toUpperCase();
  const colors = COLORS.some(([, hex]) => hex === current) ? COLORS : [['Current color', current], ...COLORS];
  return (
    <SwatchPicker {...group} shape="circular" selectedValue={current} onSelectionChange={(_, data) => onChange(data.selectedValue)}>
      {colors.map(([name, hex]) => (
        <ColorSwatch key={hex} color={hex} value={hex} aria-label={name} />
      ))}
    </SwatchPicker>
  );
};
