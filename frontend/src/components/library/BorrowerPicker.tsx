import React, { useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Combobox, Option } from '@fluentui/react-components';
import { useDebounced } from '@/hooks/useDebounced';
import { api, type Borrower } from '@/integrations/api/client';
import { about } from './format';

/** Find a student or teacher by name or ID. A scanned card (the ID and Enter) picks them at once. */
const BorrowerPicker: React.FC<{ id: string; autoFocus?: boolean; onPick: (borrower: Borrower) => void }> = ({ id, autoFocus, onPick }) => {
  const [typed, setTyped] = useState('');
  const [searching, setSearching] = useState(false);
  const search = useDebounced(typed.trim());
  const found = useQuery({
    queryKey: ['library', 'borrowers', search],
    queryFn: () => api.library.findBorrowers(search),
    enabled: search !== '',
    placeholderData: keepPreviousData,
  });
  const people = search === '' ? [] : found.data ?? [];
  // A scanner is faster than the search: never pick from the list of what was typed before
  const isCurrent = search === typed.trim() && !found.isPlaceholderData;
  const pick = (borrower: Borrower) => {
    setTyped('');
    onPick(borrower);
  };
  const pickExact = async (number: string) => {
    setSearching(true);
    try {
      const same = (await api.library.findBorrowers(number)).find((p) => p.number.toLowerCase() === number.toLowerCase());
      if (same) pick(same);
    } catch {
      // The list below shows what is wrong
    } finally {
      setSearching(false);
    }
  };
  return (
    <Combobox
      id={id}
      freeform
      autoFocus={autoFocus}
      style={{ minWidth: 0, width: '100%' }}
      listbox={{ style: { maxHeight: 320 } }}
      positioning={{ position: 'below', align: 'start', autoSize: 'width', fallbackPositions: ['above-start'] }}
      placeholder="Type a name, or scan the ID card"
      value={typed}
      selectedOptions={[]}
      onChange={(e) => setTyped(e.target.value)}
      onKeyDown={(e) => {
        const nothingChosen = !isCurrent || people.length === 0 || !e.currentTarget.getAttribute('aria-activedescendant');
        if (e.key === 'Enter' && typed.trim() && !searching && nothingChosen) void pickExact(typed.trim());
      }}
      onOptionSelect={(_, data) => {
        const person = people.find((p) => String(p.user_id) === data.optionValue);
        if (person && isCurrent) pick(person);
      }}
    >
      {people.map((p) => (
        <Option key={p.user_id} value={String(p.user_id)} text={p.name}>{`${p.name} (${p.number}), ${about(p)}`}</Option>
      ))}
      {people.length === 0 && (
        <Option disabled value="" text="">
          {search === '' ? 'Type to search' : found.isError ? "Couldn't search. Try again" : found.isFetching ? 'Searching…' : 'Nobody found'}
        </Option>
      )}
    </Combobox>
  );
};

export default BorrowerPicker;
