import { useQuery } from '@tanstack/react-query';
import { api } from '@/integrations/api/client';

/** Name, address and logo of the university, for documents and ID cards. */
export const useUniversity = () => useQuery({ queryKey: ['university'], queryFn: api.university.get, staleTime: 5 * 60_000 });
