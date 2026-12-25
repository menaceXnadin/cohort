import { confirmDialog } from '@/lib/confirmDialog';
import { useEmailEnabled } from './useEmailEnabled';

/**
 * While email is on, a new account's password link goes to the address that was typed: ask whether it is right.
 * `access` says what the person who opens the link gets to see or do.
 */
export const useConfirmAddress = () => {
  const emails = useEmailEnabled();
  return async (email: string, access: string): Promise<boolean> =>
    !emails || confirmDialog({
      title: `Is ${email.trim()} right?`,
      description: `We email a link there. Whoever opens it ${access}.`,
      action: 'Yes, add them',
    });
};
