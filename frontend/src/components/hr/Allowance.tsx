import React, { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { NumberField } from '@/components/fluent/fields';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { ErrorState } from '@/components/feedback/ErrorState';
import { LEAVE_TYPES } from '@/components/leave/format';
import { useToast } from '@/hooks/use-toast';
import { api, type LeaveAllowance, type LeaveType } from '@/integrations/api/client';

const AllowanceForm: React.FC<{ allowance: LeaveAllowance }> = ({ allowance }) => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [values, setValues] = useState(allowance);
  const save = useMutation({
    mutationFn: () => api.hr.saveAllowance(values),
    onSuccess: () => {
      toast({ title: 'Paid leave saved' });
      void queryClient.invalidateQueries({ queryKey: ['hr'] });
      void queryClient.invalidateQueries({ queryKey: ['leave'] });
    },
  });
  return (
    <Card className="max-w-2xl p-5">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!save.isPending) save.mutate();
        }}
      >
        <h2 className="text-subheading text-text-primary">Paid days of leave a year</h2>
        <div className="grid gap-4 sm:grid-cols-2">
          {(Object.keys(LEAVE_TYPES) as LeaveType[]).map((type) => (
            <div key={type} className="space-y-1.5">
              <Label htmlFor={`allowance-${type}`}>{LEAVE_TYPES[type]}</Label>
              <NumberField
                id={`allowance-${type}`} min={0} max={366} value={values[type]} placeholder="No limit"
                onChange={(v) => setValues((old) => ({ ...old, [type]: v }))}
              />
            </div>
          ))}
        </div>
        <p className="text-body text-text-muted">
          For everybody who works here, from January to December. More days than this are unpaid: each costs the basic salary divided by the working
          days of the month. Leave a field empty for no limit. A change counts for this whole year, but not for finished payslips.
        </p>
        {save.isError && <p role="alert" className="text-body text-status-error">{save.error.message}</p>}
        <Button type="submit" disabled={save.isPending}>{save.isPending ? 'Saving…' : 'Save'}</Button>
      </form>
    </Card>
  );
};

/** How much leave of each type is paid. */
const Allowance: React.FC = () => {
  const query = useQuery({ queryKey: ['hr', 'allowance'], queryFn: () => api.hr.getAllowance() });
  if (query.isError) return <ErrorState title="Couldn't load the paid leave" message={query.error.message} onRetry={() => void query.refetch()} />;
  return query.data ? <AllowanceForm allowance={query.data} /> : <Skeleton className="h-64 w-full" />;
};

export default Allowance;
