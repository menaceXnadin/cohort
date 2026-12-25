import { useQuery } from '@tanstack/react-query';
import { api } from '@/integrations/api/client';

/** Whether the server sends email. For admins only; false until it is known. */
export const useEmailEnabled = (): boolean =>
  useQuery({ queryKey: ['email-status'], queryFn: () => api.email.status() }).data?.enabled ?? false;
