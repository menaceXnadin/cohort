import React from 'react';
import { useUniversity } from '@/hooks/useUniversity';
import { api } from '@/integrations/api/client';

/** The university at the top of a printed document; nothing until it is filled in under Settings. */
const UniversityHead: React.FC = () => {
  const { data: u } = useUniversity();
  if (!u || (!u.name && !u.logo_at)) return null;
  const contact = [u.address, u.phone, u.email, u.website].filter(Boolean).join(' · ');
  return (
    <div className="flex items-center gap-4">
      {u.logo_at && <img src={api.university.logoUrl(u.logo_at)} alt="" className="h-14 max-w-40 shrink-0 object-contain" />}
      <div className="min-w-0">
        <p className="break-words text-section-title">{u.name}</p>
        {contact && <p className="break-words text-caption text-text-muted">{contact}</p>}
      </div>
    </div>
  );
};

export default UniversityHead;
