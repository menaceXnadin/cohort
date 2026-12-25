import React, { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { NumberField } from '@/components/fluent/fields';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { ErrorState } from '@/components/feedback/ErrorState';
import { useToast } from '@/hooks/use-toast';
import { api, type LibraryRules } from '@/integrations/api/client';

const FIELDS: { name: keyof LibraryRules; label: string; min: number; max: number }[] = [
  { name: 'student_books', label: 'Books a student can have', min: 1, max: 100 },
  { name: 'student_days', label: 'Days for a student', min: 1, max: 365 },
  { name: 'teacher_books', label: 'Books a teacher can have', min: 1, max: 100 },
  { name: 'teacher_days', label: 'Days for a teacher', min: 1, max: 365 },
  { name: 'max_renewals', label: 'Times a loan can be renewed', min: 0, max: 20 },
  { name: 'fine_per_day', label: 'Fine for each late day (Rs.)', min: 0, max: 10_000 },
  { name: 'max_fine', label: 'Most a late book costs (Rs.)', min: 1, max: 1_000_000 },
];

const RulesForm: React.FC<{ rules: LibraryRules }> = ({ rules }) => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [values, setValues] = useState<Record<keyof LibraryRules, number | null>>(rules);
  const save = useMutation({
    mutationFn: () => api.library.saveRules(values as LibraryRules),
    onSuccess: () => {
      toast({ title: 'Rules saved' });
      void queryClient.invalidateQueries({ queryKey: ['library'] });
    },
  });
  const ready = FIELDS.every(({ name }) => name === 'max_fine' || values[name] !== null);
  return (
    <Card className="max-w-2xl space-y-4 p-5">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (ready && !save.isPending) save.mutate();
        }}
      >
        <div className="grid gap-4 sm:grid-cols-2">
          {FIELDS.map(({ name, label, min, max }) => (
            <div key={name} className="space-y-1.5">
              <Label htmlFor={`rule-${name}`}>{label}</Label>
              <NumberField
                id={`rule-${name}`} min={min} max={max} value={values[name]} placeholder={name === 'max_fine' ? 'No limit' : undefined}
                onChange={(v) => setValues((old) => ({ ...old, [name]: v }))}
              />
            </div>
          ))}
        </div>
        <p className="text-body text-text-muted">
          New days count from the next loan or renewal. The fine also counts for books that are already late. Teachers aren't fined.
        </p>
        {save.isError && <p role="alert" className="text-body text-status-error">{save.error.message}</p>}
        <Button type="submit" disabled={!ready || save.isPending}>{save.isPending ? 'Saving…' : 'Save'}</Button>
      </form>
    </Card>
  );
};

/** How many books, for how long, and what being late costs. */
const Rules: React.FC = () => {
  const query = useQuery({ queryKey: ['library', 'rules'], queryFn: () => api.library.getRules() });
  if (query.isError) return <ErrorState title="Couldn't load the rules" message={query.error.message} onRetry={() => void query.refetch()} />;
  return query.data ? <RulesForm rules={query.data} /> : <Skeleton className="h-64 w-full" />;
};

export default Rules;
