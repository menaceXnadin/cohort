import React, { useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Combobox, Option } from '@fluentui/react-components';
import { useDebounced } from '@/hooks/useDebounced';
import { api, type StaffAccountOption } from '@/integrations/api/client';

interface AccountSearchProps {
  id: string;
  value: StaffAccountOption | null;
  onChange: (account: StaffAccountOption | null) => void;
}

/** Find a teacher or administrator who has no staff record yet. */
const AccountSearch: React.FC<AccountSearchProps> = ({ id, value, onChange }) => {
  const [typed, setTyped] = useState<string | null>(null);
  const search = useDebounced((typed ?? '').trim());
  const found = useQuery({
    queryKey: ['hr', 'accounts', search],
    queryFn: () => api.hr.findAccounts(search),
    enabled: search !== '',
    placeholderData: keepPreviousData,
  });
  const accounts = search === '' ? [] : found.data ?? [];
  // Until the new search answers, the options belong to the previous one
  const stale = (typed ?? '').trim() !== search || found.isPlaceholderData;
  return (
    <Combobox
      id={id}
      freeform
      style={{ minWidth: 0, width: '100%' }}
      listbox={{ style: { maxHeight: 320 } }}
      positioning={{ position: 'below', align: 'start', autoSize: 'width', fallbackPositions: ['above-start'] }}
      placeholder="Type a name or ID"
      value={typed ?? value?.name ?? ''}
      selectedOptions={value ? [String(value.user_id)] : []}
      onChange={(e) => setTyped(e.target.value)}
      onBlur={() => {
        if (typed?.trim() === '') onChange(null);
        setTyped(null);
      }}
      onOptionSelect={(_, data) => {
        const account = accounts.find((a) => String(a.user_id) === data.optionValue);
        if (!account || stale) return;
        onChange(account);
        setTyped(null);
      }}
    >
      {accounts.map((a) => (
        <Option key={a.user_id} value={String(a.user_id)} text={a.name} disabled={stale}>
          {`${a.name}, ${a.is_teacher ? 'teacher' : 'administrator'}${a.number ? ` ${a.number}` : ''}`}
        </Option>
      ))}
      {accounts.length === 0 && (
        <Option disabled value="" text="">
          {search === '' ? 'Type to search' : found.isError ? "Couldn't search. Try again" : found.isFetching ? 'Searching…' : 'Nobody found without a staff record'}
        </Option>
      )}
    </Combobox>
  );
};

export default AccountSearch;
