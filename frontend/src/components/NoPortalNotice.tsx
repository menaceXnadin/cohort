import * as React from 'react';
import { LockClosed24Regular } from '@fluentui/react-icons';
import { Button } from '@/components/ui/button';
import { useAuth } from '@/contexts/useAuth';

/** Shown when a signed-in account has a role this app has no portal for. */
export const NoPortalNotice: React.FC = () => {
  const { signOut } = useAuth();
  return (
    <main className="flex min-h-screen items-center justify-center bg-surface-canvas p-4">
      <div role="alert" className="w-full max-w-md rounded-lg bg-surface-default p-6 text-center shadow">
        <div className="mx-auto mb-4 grid h-12 w-12 place-items-center rounded-full bg-status-warning-subtle text-status-warning">
          <LockClosed24Regular aria-hidden />
        </div>
        <h1 className="text-subheading text-text-primary">Your account has no portal</h1>
        <p className="mt-1 text-body text-text-muted">
          You're signed in, but your role doesn't give you access to a portal. Ask an administrator to check your account.
        </p>
        <Button className="mt-6" onClick={() => void signOut()}>Sign out</Button>
      </div>
    </main>
  );
};
