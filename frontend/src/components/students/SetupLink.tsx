import React from 'react';
import { CheckmarkCircle20Filled, Copy16Regular } from '@fluentui/react-icons';
import { MessageBar } from '@/components/attendance-admin/shared';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { useToast } from '@/hooks/use-toast';
import { useEmailEnabled } from '@/hooks/useEmailEnabled';

/** The one-time link with which a new person chooses their password. */
const SetupLink: React.FC<{ name: string; url: string; expiresAt: string | null }> = ({ name, url, expiresAt }) => {
  const { toast } = useToast();
  const emailed = useEmailEnabled();
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(url);
      toast({ title: 'Link copied' });
    } catch {
      toast({ title: "Couldn't copy the link", description: 'Select it and copy it yourself.', variant: 'destructive' });
    }
  };
  return (
    <MessageBar tone="success" icon={<CheckmarkCircle20Filled />}>
      <p>
        {emailed ? `${name} gets a link by email. If it doesn't arrive, give them this one, and nobody else.` : `Give this link to ${name}, and to nobody else.`}{' '}
        They choose their password with it
        {expiresAt && ` until ${new Date(expiresAt).toLocaleDateString('en-US', { month: 'long', day: 'numeric' })}`}. It is shown only now.
      </p>
      <div className="mt-2 flex gap-2">
        <Input readOnly aria-label="Link to choose a password" value={url} onFocus={(e) => e.target.select()} />
        <Button variant="outline" onClick={() => void copy()}><Copy16Regular aria-hidden /> Copy</Button>
      </div>
    </MessageBar>
  );
};

export default SetupLink;
