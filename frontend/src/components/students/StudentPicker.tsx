import React, { useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Combobox, Option } from '@fluentui/react-components';
import { useDebounced } from '@/hooks/useDebounced';
import { api } from '@/integrations/api/client';
import type { Student } from '@/integrations/api/types';

const LIMIT = 50;

interface StudentPickerProps {
  facultyId: number;
  semester: number;
  value: Student | null;
  onChange: (student: Student) => void;
  disabled?: boolean;
  'aria-label': string;
}

/** Choose a student of one class, from the list or by typing part of the name or student ID. */
const StudentPicker: React.FC<StudentPickerProps> = ({ facultyId, semester, value, onChange, disabled, ...field }) => {
  const [typed, setTyped] = useState<string | null>(null);
  const search = useDebounced((typed ?? '').trim());
  const query = { faculty_id: facultyId, semester: [semester], search, limit: LIMIT };
  const found = useQuery({
    queryKey: ['students', 'list', query],
    queryFn: () => api.students.list(query),
    enabled: !disabled,
    placeholderData: keepPreviousData,
  });
  // Until the new search answers, the options belong to the previous one and can't be chosen.
  const stale = (typed ?? '').trim() !== search || found.isPlaceholderData;
  const students = found.data?.items ?? [];
  const more = (found.data?.total ?? 0) - students.length;
  return (
    <Combobox
      {...field}
      freeform
      disabled={disabled}
      style={{ minWidth: 0, width: '100%' }}
      listbox={{ style: { maxHeight: 320 } }}
      positioning={{ position: 'below', align: 'start', autoSize: 'width', fallbackPositions: ['above-start'] }}
      placeholder="Select or type a name"
      value={typed ?? value?.name ?? ''}
      selectedOptions={value ? [value.id] : []}
      onChange={(e) => setTyped(e.target.value)}
      onBlur={() => setTyped(null)}
      onOptionSelect={(_, data) => {
        const student = students.find((s) => s.id === data.optionValue);
        if (!student) return;
        onChange(student);
        setTyped(null);
      }}
    >
      {students.map((s) => (
        <Option key={s.id} value={s.id} disabled={stale} text={s.name}>{`${s.name} (${s.studentId})`}</Option>
      ))}
      {(students.length === 0 || more > 0) && (
        <Option disabled value="" text="">
          {found.isError
            ? "Couldn't load the students"
            : students.length > 0
              ? `${more} more: type to find them`
              : found.isFetching || stale
                ? 'Loading…'
                : 'No student found'}
        </Option>
      )}
    </Combobox>
  );
};

export default StudentPicker;
