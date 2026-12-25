import React, { useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { ErrorState } from '@/components/feedback/ErrorState';
import { useToast } from '@/hooks/use-toast';
import { api, parseApiError, type Loan, type ReturnedBook } from '@/integrations/api/client';
import BorrowerPicker from './BorrowerPicker';
import LoanRow from './LoanRow';
import LostDialog from './LostDialog';
import ReturnDialog, { type FineDue } from './ReturnDialog';
import { about, countDays, day, money } from './format';

/** A copy number, typed or scanned: a scanner types it and presses Enter. */
const NumberForm: React.FC<{
  id: string; action: string; busy: boolean; error?: string; autoFocus?: boolean; inputRef: React.RefObject<HTMLInputElement>;
  value: string; onChange: (value: string) => void; onSubmit: (number: string) => void;
}> = ({ id, action, busy, error, autoFocus, inputRef, value, onChange, onSubmit }) => (
  <form
    className="space-y-1.5"
    onSubmit={(e) => {
      e.preventDefault();
      if (value.trim() && !busy) onSubmit(value.trim());
    }}
  >
    <Label htmlFor={id}>Copy number</Label>
    <div className="flex gap-2">
      <Input
        id={id} ref={inputRef} autoFocus={autoFocus} autoComplete="off" maxLength={32} placeholder="Type it, or scan the book" value={value}
        aria-invalid={!!error} aria-describedby={error ? `${id}-error` : undefined} onChange={(e) => onChange(e.target.value)}
      />
      <Button type="submit" disabled={!value.trim() || busy}>{action}</Button>
    </div>
    {error && <p id={`${id}-error`} role="alert" className="text-body text-status-error">{error}</p>}
  </form>
);

const Lending: React.FC = () => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [userId, setUserId] = useState<number | null>(null);
  const [number, setNumber] = useState('');
  const [lost, setLost] = useState<Loan | null>(null);
  const [served, setServed] = useState(false);
  const query = useQuery({
    queryKey: ['library', 'borrower', userId],
    queryFn: () => api.library.getBorrower(userId!),
    enabled: userId !== null,
  });
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ['library'] });
  const lend = useMutation({
    mutationFn: (copy: string) => api.library.lend(userId!, copy),
    onSuccess: ({ due_on }) => {
      toast({ title: `Lent until ${day(due_on)}` });
      setNumber('');
      refresh();
    },
    onSettled: () => input.current?.focus(),
  });
  const renew = useMutation({
    mutationFn: (loan: Loan) => api.library.renew(loan.id),
    onSuccess: ({ due_on }) => toast({ title: `Renewed until ${day(due_on)}` }),
    onError: (error: Error) => toast({ title: 'Not renewed', description: error.message, variant: 'destructive' }),
    onSettled: refresh,
  });
  const show = (id: number | null) => {
    setUserId(id);
    setServed(true);
    setNumber('');
    lend.reset();
  };
  const who = query.data;
  return (
    <Card className="overflow-hidden">
      <div className="space-y-4 p-5">
        <h2 className="text-subheading text-text-primary">Lend</h2>
        {userId === null ? (
          <div className="space-y-1.5">
            <Label htmlFor="borrower">Student or teacher</Label>
            <BorrowerPicker id="borrower" autoFocus={served} onPick={(b) => show(b.user_id)} />
          </div>
        ) : query.isError ? (
          <ErrorState title="Couldn't load this person" message={query.error.message} onRetry={() => void query.refetch()} />
        ) : !who ? (
          <Skeleton className="h-24 w-full" />
        ) : (
          <>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <div className="flex flex-wrap items-center gap-2 text-body-strong text-text-primary">
                  {who.name} {!who.is_here && <Badge variant="secondary">Left</Badge>}
                </div>
                <p className="text-caption text-text-muted">{who.number} · {about(who)}</p>
                <p className="text-caption text-text-muted">Has {who.loans.length} of {who.limit} books</p>
              </div>
              <Button variant="outline" size="sm" onClick={() => show(null)}>Next person</Button>
            </div>
            <NumberForm
              id="lend-number" action="Lend" autoFocus busy={lend.isPending} error={lend.error?.message} inputRef={input} value={number}
              onChange={(v) => {
                setNumber(v);
                lend.reset();
              }}
              onSubmit={(copy) => lend.mutate(copy)}
            />
          </>
        )}
      </div>
      {who && userId !== null && who.loans.length > 0 && (
        <ul className="divide-y divide-border-subtle border-t border-border-subtle">
          {who.loans.map((loan) => (
            <LoanRow key={loan.id} loan={loan}>
              {loan.can_renew && (
                <Button size="sm" variant="outline" disabled={renew.isPending} aria-label={`Renew ${loan.title}`} onClick={() => renew.mutate(loan)}>Renew</Button>
              )}
              <Button size="sm" variant="ghost" aria-label={`Record ${loan.title} as lost`} onClick={() => setLost(loan)}>Lost</Button>
            </LoanRow>
          ))}
        </ul>
      )}
      {lost && who && (
        <LostDialog
          loan={lost} borrower={who} price={lost.price ?? null} onClose={() => setLost(null)}
          onDone={() => {
            toast({ title: 'Recorded as lost' });
            setLost(null);
            refresh();
          }}
        />
      )}
    </Card>
  );
};

const Returning: React.FC = () => {
  const queryClient = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [number, setNumber] = useState('');
  const [fine, setFine] = useState<FineDue | null>(null);
  const [done, setDone] = useState<(ReturnedBook & { key: number })[]>([]);
  const taken = (book: ReturnedBook) => {
    setDone((list) => [{ ...book, key: (list[0]?.key ?? 0) + 1 }, ...list].slice(0, 10));
    setNumber('');
    setFine(null);
    void queryClient.invalidateQueries({ queryKey: ['library'] });
    if (book.charged) void queryClient.invalidateQueries({ queryKey: ['fees'] });
  };
  const back = useMutation({
    mutationFn: (copy: string) => api.library.takeBack({ number: copy }),
    onSuccess: (book) => {
      taken(book);
      input.current?.focus();
    },
    onError: (error) => {
      const info = parseApiError(error);
      if (info.code === 'fine_due') setFine((info.detail as { details: FineDue }).details);
    },
  });
  const error = back.isError && parseApiError(back.error).code !== 'fine_due' ? back.error.message : undefined;
  return (
    <Card className="overflow-hidden">
      <div className="space-y-4 p-5">
        <h2 className="text-subheading text-text-primary">Take back</h2>
        <NumberForm
          id="return-number" action="Take back" busy={back.isPending} error={error} inputRef={input} value={number}
          onChange={(v) => {
            setNumber(v);
            back.reset();
          }}
          onSubmit={(copy) => back.mutate(copy)}
        />
      </div>
      {done.length > 0 && (
        <ul className="divide-y divide-border-subtle border-t border-border-subtle" aria-label="Taken back just now" aria-live="polite">
          {done.map((b) => (
            <li key={b.key} className="px-5 py-3">
              <p className="break-words text-body-strong text-text-primary">{b.title}</p>
              <p className="text-caption text-text-muted">
                Copy {b.number} from {b.name}
                {b.days_late > 0 && ` · ${countDays(b.days_late)} late${b.charged ? `, ${money(b.charged)} charged` : ', no fine'}`}
              </p>
            </li>
          ))}
        </ul>
      )}
      {fine && <ReturnDialog due={fine} onDone={taken} onClose={() => setFine(null)} />}
    </Card>
  );
};

/** Where books go out and come back. */
const Desk: React.FC = () => (
  <div className="grid items-start gap-4 lg:grid-cols-2">
    <Lending />
    <Returning />
  </div>
);

export default Desk;
