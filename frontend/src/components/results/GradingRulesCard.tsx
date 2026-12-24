import React, { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Add16Regular, Delete16Regular } from '@fluentui/react-icons';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { ErrorState } from '@/components/feedback/ErrorState';
import { NumberField } from '@/components/fluent/fields';
import { useAuth } from '@/contexts/useAuth';
import { useToast } from '@/hooks/use-toast';
import { api, type GradeStep, type GradingRules } from '@/integrations/api/client';
import { hasPermission } from '@/lib/permissions';

const RulesForm: React.FC<{ saved: GradingRules }> = ({ saved }) => {
  const { user } = useAuth();
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [rules, setRules] = useState(saved);
  const readOnly = !hasPermission(user, 'manage_results');
  const save = useMutation({
    mutationFn: () => api.results.updateGradingRules(rules),
    onSuccess: (next) => {
      queryClient.setQueryData(['results', 'grading-rules'], next);
      void queryClient.invalidateQueries({ queryKey: ['results', 'sheet'] });
      setRules(next);
      toast({ title: 'Grading rules saved' });
    },
    onError: (error: Error) =>
      toast({ title: 'Not saved', description: error.message.replace(/Value error, /g, ''), variant: 'destructive' }),
  });

  const number = (name: 'internal_max' | 'final_max' | 'part_pass_percentage', label: string, min: number, max: number) => (
    <div className="space-y-1.5">
      <Label htmlFor={`rules-${name}`}>{label}</Label>
      <NumberField
        id={`rules-${name}`}
        min={min}
        max={max}
        value={rules[name]}
        disabled={readOnly}
        onChange={(n) => n !== null && setRules((r) => ({ ...r, [name]: n }))}
      />
    </div>
  );
  const setStep = (index: number, change: Partial<GradeStep>) =>
    setRules((r) => ({ ...r, scale: r.scale.map((s, i) => (i === index ? { ...s, ...change } : s)) }));
  const last = rules.scale.length - 1;

  return (
    <Card className="space-y-5 p-5">
      <p className="text-body text-text-muted">
        These are common defaults, not an official scale, so check them against your university's rules. Changes apply to
        results that haven't been published yet. Published results keep the rules they were published with.
      </p>
      <div className="grid gap-4 sm:grid-cols-3">
        {number('internal_max', 'Internal marks, out of', 1, 1000)}
        {number('final_max', 'Final exam marks, out of', 1, 1000)}
        {number('part_pass_percentage', 'Needed in each part to pass (%)', 0, 100)}
      </div>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Grade</TableHead>
            <TableHead>From (%)</TableHead>
            <TableHead>Grade points</TableHead>
            <TableHead><span className="sr-only">Remove</span></TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {rules.scale.map((step, i) => (
            <TableRow key={i}>
              <TableCell>
                <Input
                  aria-label={`Letter of grade ${i + 1}`}
                  className="w-20"
                  maxLength={4}
                  value={step.letter}
                  disabled={readOnly}
                  onChange={(e) => setStep(i, { letter: e.target.value.trim() })}
                />
              </TableCell>
              <TableCell>
                <NumberField
                  aria-label={`Lowest percentage for ${step.letter || `grade ${i + 1}`}`}
                  className="w-28"
                  min={0}
                  max={100}
                  value={step.min_percentage}
                  disabled={readOnly || i === last}
                  onChange={(n) => n !== null && setStep(i, { min_percentage: n })}
                />
              </TableCell>
              <TableCell>
                <NumberField
                  aria-label={`Grade points of ${step.letter || `grade ${i + 1}`}`}
                  className="w-28"
                  min={0}
                  max={10}
                  step={0.1}
                  value={step.points}
                  disabled={readOnly || i === last}
                  onChange={(n) => n !== null && setStep(i, { points: n })}
                />
              </TableCell>
              <TableCell className="text-right">
                {i === last ? (
                  <span className="text-caption text-text-muted">Failing grade</span>
                ) : (
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={`Remove ${step.letter || `grade ${i + 1}`}`}
                    disabled={readOnly || rules.scale.length <= 2}
                    onClick={() => setRules((r) => ({ ...r, scale: r.scale.filter((_, j) => j !== i) }))}
                  >
                    <Delete16Regular aria-hidden />
                  </Button>
                )}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {!readOnly && (
        <div className="flex flex-wrap justify-between gap-2">
          <Button
            variant="outline"
            disabled={rules.scale.length >= 15}
            onClick={() =>
              setRules((r) => ({
                ...r,
                scale: [...r.scale.slice(0, -1), { letter: '', min_percentage: 0, points: 0 }, r.scale[r.scale.length - 1]],
              }))
            }
          >
            <Add16Regular aria-hidden /> Add a grade
          </Button>
          <Button
            disabled={save.isPending || rules.scale.some((s) => !s.letter) || JSON.stringify(rules) === JSON.stringify(saved)}
            onClick={() => save.mutate()}
          >
            Save
          </Button>
        </div>
      )}
    </Card>
  );
};

const GradingRulesCard: React.FC = () => {
  const query = useQuery({ queryKey: ['results', 'grading-rules'], queryFn: () => api.results.getGradingRules() });
  if (query.isError) return <ErrorState title="Couldn't load the grading rules" onRetry={() => void query.refetch()} />;
  return query.data ? <RulesForm saved={query.data} /> : <Skeleton className="h-64 w-full" />;
};

export default GradingRulesCard;
