import React from 'react';
import { useQuery } from '@tanstack/react-query';
import { Card } from '@/components/ui/card';
import { api } from '@/integrations/api/client';
import { RELATIONS } from './relations';

/** Tells the signed-in student who can see their records. Nothing when nobody can. */
const MyGuardiansCard: React.FC = () => {
  const { data } = useQuery({ queryKey: ['guardians', 'me'], queryFn: () => api.guardians.getMine() });
  if (!data?.length) return null;
  return (
    <Card className="border-0 bg-surface-default shadow">
      <div className="border-b border-border-subtle px-5 py-4">
        <h2 className="text-subheading text-text-primary">Who can see your records</h2>
        <p className="text-caption text-text-muted">
          These guardians see your attendance, published results and fees. Ask the student office if someone shouldn't be here.
        </p>
      </div>
      <ul className="divide-y divide-border-subtle">
        {data.map((g) => (
          <li key={g.id} className="px-5 py-3">
            <p className="break-words text-body-strong text-text-primary">{g.full_name}</p>
            <p className="break-all text-caption text-text-muted">{RELATIONS[g.relation]} · {g.email}</p>
          </li>
        ))}
      </ul>
    </Card>
  );
};

export default MyGuardiansCard;
