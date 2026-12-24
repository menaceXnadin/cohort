import React, { useDeferredValue, useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Combobox, Option } from '@fluentui/react-components';
import { api } from '@/integrations/api/client';

export interface PickedTeacher {
  id: number;
  name: string;
}

interface TeacherPickerProps {
  value: PickedTeacher | null;
  onChange: (teacher: PickedTeacher | null) => void;
  'aria-label': string;
}

/** Find a teacher by typing part of the name or teacher ID. Clearing the text chooses nobody. */
const TeacherPicker: React.FC<TeacherPickerProps> = ({ value, onChange, ...field }) => {
  const [typed, setTyped] = useState<string | null>(null);
  const search = useDeferredValue((typed ?? '').trim());
  const found = useQuery({
    queryKey: ['teachers', 'search', search],
    queryFn: () => api.teachers.search(search),
    enabled: search !== '',
    placeholderData: keepPreviousData,
  });
  const teachers = search === '' ? [] : found.data ?? [];
  return (
    <Combobox
      {...field}
      freeform
      style={{ minWidth: 0, width: '100%' }}
      listbox={{ style: { maxHeight: 320 } }}
      positioning={{ position: 'below', align: 'start', autoSize: 'width', fallbackPositions: ['above-start'] }}
      placeholder="Type a teacher's name"
      value={typed ?? value?.name ?? ''}
      selectedOptions={value ? [String(value.id)] : []}
      onChange={(e) => setTyped(e.target.value)}
      onBlur={() => {
        if (typed?.trim() === '') onChange(null);
        setTyped(null);
      }}
      onOptionSelect={(_, data) => {
        const teacher = teachers.find((t) => String(t.id) === data.optionValue);
        if (!teacher) return;
        onChange({ id: teacher.id, name: teacher.name });
        setTyped(null);
      }}
    >
      {teachers.map((t) => (
        <Option key={t.id} value={String(t.id)} text={t.name}>{`${t.name} (${t.teacher_id})`}</Option>
      ))}
      {teachers.length === 0 && (
        <Option disabled value="" text="">
          {search === '' ? 'Type to search' : found.isFetching ? 'Searching…' : 'No teacher found'}
        </Option>
      )}
    </Combobox>
  );
};

export default TeacherPicker;
