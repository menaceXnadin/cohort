import React from 'react';
import { useQuery } from '@tanstack/react-query';
import { SelectField } from '@/components/fluent/fields';
import { Label } from '@/components/ui/label';
import { api } from '@/integrations/api/client';
import { RESIDENTS, count, freeBeds, money } from './format';

interface RoomChoiceProps {
  hostelId: number | null;
  roomId: number | null;
  /** The room someone is leaving. */
  except?: number;
  onChange: (hostelId: number, roomId: number | null) => void;
}

/** A hostel, then one of its rooms with a free bed. */
const RoomChoice: React.FC<RoomChoiceProps> = ({ hostelId, roomId, except, onChange }) => {
  const hostels = useQuery({ queryKey: ['hostel', 'list'], queryFn: () => api.hostel.getAll() });
  const hostel = useQuery({ queryKey: ['hostel', 'one', hostelId], queryFn: () => api.hostel.get(hostelId!), enabled: hostelId !== null });
  const rooms = (hostel.data?.room_list ?? []).filter((r) => freeBeds(r) > 0 && r.id !== except);
  const full = !!hostel.data && rooms.length === 0;
  const failed = hostels.isError || hostel.isError;
  return (
    <>
      <div className="space-y-1.5">
        <Label htmlFor="place-hostel">Hostel</Label>
        <SelectField
          id="place-hostel" value={hostelId} placeholder="Choose a hostel" onChange={(v) => onChange(Number(v), null)}
          options={(hostels.data ?? []).map((h) => ({ value: h.id, label: `${h.name} (${RESIDENTS[h.residents].toLowerCase()}, ${count(Math.max(h.beds - h.taken, 0), 'free bed')})` }))}
        />
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="place-room">Room</Label>
        <SelectField
          id="place-room" value={roomId} disabled={!hostel.data || full} onChange={(v) => hostelId !== null && onChange(hostelId, Number(v))}
          placeholder={full ? 'No room with a free bed' : 'Choose a room'}
          options={rooms.map((r) => ({
            value: r.id, label: `${r.number} (${count(freeBeds(r), 'free bed')}, ${r.monthly_fee ? `${money(r.monthly_fee)} a month` : 'no fee'})`,
          }))}
        />
      </div>
      {failed && <p role="alert" className="text-body text-status-error">Couldn't load the rooms. Close this and try again.</p>}
    </>
  );
};

export default RoomChoice;
