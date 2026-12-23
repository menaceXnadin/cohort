import React, { useState } from 'react';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { PasswordInput } from '@/components/ui/password-input';
import { useToast } from '@/hooks/use-toast';
import { api } from '@/integrations/api/client';

const MIN_LENGTH = 8; // same as the server

const EMPTY = { current: '', next: '', confirm: '' };

const ChangePasswordForm: React.FC = () => {
  const { toast } = useToast();
  const [values, setValues] = useState(EMPTY);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const field = (key: keyof typeof EMPTY) => ({
    value: values[key],
    disabled: saving,
    onChange: (e: React.ChangeEvent<HTMLInputElement>) => {
      const { value } = e.target;
      setValues((v) => ({ ...v, [key]: value }));
      setError(null);
    },
  });

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (values.next.length < MIN_LENGTH) {
      setError(`The new password needs at least ${MIN_LENGTH} characters.`);
      return;
    }
    if (values.next !== values.confirm) {
      setError("The new passwords don't match.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const { message } = await api.auth.changePassword(values.current, values.next);
      setValues(EMPTY);
      toast({ title: 'Password changed', description: message });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't change the password. Please try again.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={handleSubmit}>
      <div className="grid gap-4 px-5 py-4">
        <div className="space-y-1.5 md:max-w-[calc(50%-0.5rem)]">
          <Label htmlFor="current-password" className="text-body-strong text-text-primary">Current password</Label>
          <PasswordInput id="current-password" autoComplete="current-password" {...field('current')} />
        </div>
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor="new-password" className="text-body-strong text-text-primary">New password</Label>
            <PasswordInput id="new-password" autoComplete="new-password" {...field('next')} />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="confirm-password" className="text-body-strong text-text-primary">Confirm new password</Label>
            <PasswordInput id="confirm-password" autoComplete="new-password" {...field('confirm')} />
          </div>
        </div>
        {error && <p role="alert" className="text-body text-status-error">{error}</p>}
      </div>
      <div className="flex justify-end border-t border-border-subtle px-5 py-3">
        <Button type="submit" disabled={saving || !values.current || !values.next || !values.confirm}>
          {saving ? 'Changing…' : 'Change password'}
        </Button>
      </div>
    </form>
  );
};

export default ChangePasswordForm;
