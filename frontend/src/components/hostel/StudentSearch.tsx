import React, { useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Combobox, Option } from '@fluentui/react-components';
import { useDebounced } from '@/hooks/useDebounced';
import { api, type HostelStudent } from '@/integrations/api/client';

/** Find any student by name or ID. Those who have a place are listed with it and can't be chosen. */
const StudentSearch: React.FC<{ id: string; value: HostelStudent | null; onChange: (student: HostelStudent | null) => void }> = ({ id, value, onChange }) => {
  const [typed, setTyped] = useState<string | null>(null);
  const search = useDebounced((typed ?? '').trim());
  const found = useQuery({
    queryKey: ['hostel', 'students', search],
    queryFn: () => api.hostel.findStudents(search),
    enabled: search !== '',
    placeholderData: keepPreviousData,
  });
  const students = search === '' ? [] : found.data ?? [];
  // Until the new search answers, the options belong to the previous one
  const stale = (typed ?? '').trim() !== search || found.isPlaceholderData;
  return (
    <Combobox
      id={id}
      freeform
      style={{ minWidth: 0, width: '100%' }}
      listbox={{ style: { maxHeight: 320 } }}
      positioning={{ position: 'below', align: 'start', autoSize: 'width', fallbackPositions: ['above-start'] }}
      placeholder="Type a name or student ID"
      value={typed ?? value?.name ?? ''}
      selectedOptions={value ? [String(value.id)] : []}
      onChange={(e) => setTyped(e.target.value)}
      onBlur={() => {
        if (typed?.trim() === '') onChange(null);
        setTyped(null);
      }}
      onOptionSelect={(_, data) => {
        const student = students.find((s) => String(s.id) === data.optionValue);
        if (!student || stale || student.place) return;
        onChange(student);
        setTyped(null);
      }}
    >
      {students.map((s) => (
        <Option key={s.id} value={String(s.id)} text={s.name} disabled={stale || !!s.place}>
          {`${s.name} (${s.student_number}), ${s.place ? `lives in ${s.place}` : `${s.faculty_name ?? '—'}, semester ${s.semester}`}`}
        </Option>
      ))}
      {students.length === 0 && (
        <Option disabled value="" text="">
          {search === '' ? 'Type to search' : found.isError ? "Couldn't search. Try again" : found.isFetching ? 'Searching…' : 'No student found'}
        </Option>
      )}
    </Combobox>
  );
};

export default StudentSearch;
