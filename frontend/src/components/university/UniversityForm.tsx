import React, { useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { ImageAdd20Regular } from '@fluentui/react-icons';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { ErrorState } from '@/components/feedback/ErrorState';
import { useToast } from '@/hooks/use-toast';
import { useUniversity } from '@/hooks/useUniversity';
import { api, type University, type UniversityWords } from '@/integrations/api/client';

const MAX_LOGO = 2 * 1024 * 1024;

const FIELDS: { name: keyof UniversityWords; label: string; max: number; hint?: string }[] = [
  { name: 'name', label: 'Name', max: 120 },
  { name: 'address', label: 'Address', max: 200 },
  { name: 'phone', label: 'Phone', max: 50 },
  { name: 'email', label: 'Email', max: 120 },
  { name: 'website', label: 'Website', max: 120 },
  { name: 'card_signer', label: 'Who signs ID cards', max: 60, hint: 'For example Registrar. Printed under the line for the signature.' },
];

const Logo: React.FC<{ logoAt: string | null }> = ({ logoAt }) => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const picker = useRef<HTMLInputElement>(null);
  const change = useMutation({
    mutationFn: async (file: File | null) => {
      if (file && file.size > MAX_LOGO) throw new Error('This picture is larger than 2 MB. Choose a smaller one.');
      return file ? api.university.setLogo(file) : api.university.removeLogo();
    },
    onSuccess: (saved, file) => {
      queryClient.setQueryData(['university'], saved);
      toast({ title: file ? 'Logo saved' : 'Logo removed' });
    },
  });
  return (
    <div className="space-y-2">
      <h3 className="text-label text-text-primary">Logo</h3>
      <div className="flex flex-wrap items-center gap-4">
        {/* Always on white, as on paper */}
        <div className="paper flex h-20 w-40 items-center justify-center rounded-md border border-border-default bg-surface-default p-2 text-caption text-text-muted">
          {logoAt ? <img src={api.university.logoUrl(logoAt)} alt="Logo of the university" className="h-full w-full object-contain" /> : 'No logo'}
        </div>
        <input
          ref={picker} type="file" accept="image/png,image/jpeg,image/webp" className="hidden" aria-label="Logo"
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) change.mutate(file);
            e.target.value = '';
          }}
        />
        <Button type="button" variant="outline" disabled={change.isPending} onClick={() => picker.current?.click()}>
          <ImageAdd20Regular aria-hidden /> {change.isPending ? 'Saving…' : logoAt ? 'Change logo' : 'Choose a logo'}
        </Button>
        {logoAt && <Button type="button" variant="ghost" disabled={change.isPending} onClick={() => change.mutate(null)}>Remove</Button>}
      </div>
      <p className="text-caption text-text-muted">PNG or JPG, up to 2 MB. It is saved at once.</p>
      {change.isError && <p role="alert" className="text-body text-status-error">{change.error.message}</p>}
    </div>
  );
};

const Form: React.FC<{ university: University }> = ({ university }) => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [words, setWords] = useState<UniversityWords>(() => {
    const { logo_at: _, ...rest } = university;
    return rest;
  });
  const save = useMutation({
    mutationFn: () => api.university.save(words),
    onSuccess: (saved) => {
      queryClient.setQueryData(['university'], saved);
      toast({ title: 'University saved' });
    },
  });
  return (
    <Card className="space-y-6 p-5">
      <div>
        <h2 className="text-subheading text-text-primary">University</h2>
        <p className="text-body text-text-muted">Printed on receipts, payslips, transcripts, exam sheets and ID cards. Leave out what you don't want printed.</p>
      </div>
      <Logo logoAt={university.logo_at} />
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!save.isPending) save.mutate();
        }}
      >
        <div className="grid gap-4 sm:grid-cols-2">
          {FIELDS.map(({ name, label, max, hint }) => (
            <div key={name} className="space-y-1.5">
              <Label htmlFor={`university-${name}`}>{label}</Label>
              <Input
                id={`university-${name}`} value={words[name]} maxLength={max} aria-describedby={hint && `university-${name}-hint`}
                onChange={(e) => setWords((old) => ({ ...old, [name]: e.target.value }))}
              />
              {hint && <p id={`university-${name}-hint`} className="text-caption text-text-muted">{hint}</p>}
            </div>
          ))}
        </div>
        {save.isError && <p role="alert" className="text-body text-status-error">{save.error.message}</p>}
        <Button type="submit" disabled={save.isPending}>{save.isPending ? 'Saving…' : 'Save'}</Button>
      </form>
    </Card>
  );
};

/** Settings: what documents and ID cards say about the university. */
const UniversityForm: React.FC = () => {
  const query = useUniversity();
  if (query.isError) return <ErrorState title="Couldn't load the university" message={query.error.message} onRetry={() => void query.refetch()} />;
  return query.data ? <Form university={query.data} /> : <Skeleton className="h-96 w-full" />;
};

export default UniversityForm;
