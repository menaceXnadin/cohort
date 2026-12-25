import type { GuardianRelation } from '@/integrations/api/client';

export const RELATIONS: Record<GuardianRelation, string> = {
  father: 'Father',
  mother: 'Mother',
  spouse: 'Husband or wife',
  guardian: 'Guardian',
  other: 'Other relative',
};

export const RELATION_OPTIONS = Object.entries(RELATIONS).map(([value, label]) => ({ value, label }));
