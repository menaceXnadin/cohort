import React, { useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Add16Regular } from '@fluentui/react-icons';
import ApplicationDialog from '@/components/admissions/ApplicationDialog';
import EnrollAll from '@/components/admissions/EnrollAll';
import { APPLICATION_STATUS_LABELS, APPLICATION_STATUS_VARIANTS, longDate } from '@/components/admissions/format';
import RoundDialog from '@/components/admissions/RoundDialog';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { SelectField } from '@/components/fluent/fields';
import Pager from '@/components/leave/Pager';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { api, type AdmissionRound, type ApplicationStatus } from '@/integrations/api/client';

const PAGE = 50;
const ALL = 'all';
const STATUSES = Object.entries(APPLICATION_STATUS_LABELS) as [ApplicationStatus, string][];

const when = (r: AdmissionRound) =>
  r.state === 'upcoming' ? `Opens on ${longDate(r.opens_on)}` : r.state === 'open' ? `Open until ${longDate(r.closes_on)}` : `Closed since ${longDate(r.closes_on)}`;

const Applications: React.FC<{ round: AdmissionRound }> = ({ round }) => {
  const [filters, setFilters] = useState({ status: ALL, faculty: ALL, search: '' });
  const [page, setPage] = useState(0);
  const [openId, setOpenId] = useState<number | null>(null);
  const query = useQuery({
    queryKey: ['admissions', 'applications', round.id, filters, page],
    queryFn: () =>
      api.admissions.getApplications({
        round_id: round.id,
        status: filters.status === ALL ? undefined : filters.status,
        faculty_id: filters.faculty === ALL ? undefined : filters.faculty,
        search: filters.search.trim() || undefined,
        skip: page * PAGE,
        limit: PAGE,
      }),
    placeholderData: keepPreviousData,
  });
  const set = (name: keyof typeof filters) => (value: string) => {
    setFilters((f) => ({ ...f, [name]: value }));
    setPage(0);
  };
  const total = Object.values(round.counts).reduce((sum, n) => sum + n, 0);
  const data = query.data;
  return (
    <>
      <Card className="grid gap-4 p-4 sm:grid-cols-3">
        <div className="space-y-1.5">
          <Label htmlFor="application-status">Status</Label>
          <SelectField
            id="application-status"
            value={filters.status}
            onChange={set('status')}
            options={[{ value: ALL, label: `Any status (${total})` }, ...STATUSES.map(([value, label]) => ({ value, label: `${label} (${round.counts[value]})` }))]}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="application-faculty">Faculty</Label>
          <SelectField
            id="application-faculty"
            value={filters.faculty}
            onChange={set('faculty')}
            options={[{ value: ALL, label: 'All faculties' }, ...round.faculties.map((f) => ({ value: f.faculty_id, label: f.faculty_name }))]}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="application-search">Name, email or reference</Label>
          <Input id="application-search" value={filters.search} maxLength={100} onChange={(e) => set('search')(e.target.value)} />
        </div>
      </Card>
      {query.isError ? (
        <ErrorState title="Couldn't load the applications" message={query.error.message} onRetry={() => void query.refetch()} />
      ) : !data ? (
        <Skeleton className="h-64 w-full" />
      ) : data.applications.length === 0 ? (
        <EmptyState
          isFiltered={total > 0}
          title={total > 0 ? 'No applications match' : 'No applications yet'}
          description={total > 0 ? 'Try other filters.' : round.state === 'open' ? 'People apply on the website under "Apply".' : when(round)}
        />
      ) : (
        <Card className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Applicant</TableHead>
                <TableHead>Faculty</TableHead>
                <TableHead>Qualification</TableHead>
                <TableHead>Sent</TableHead>
                <TableHead>Status</TableHead>
                <TableHead><span className="sr-only">Actions</span></TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.applications.map((a) => (
                <TableRow key={a.id}>
                  <TableCell>
                    <p className="text-body-strong text-text-primary">{a.full_name}</p>
                    <p className="text-caption text-text-muted">{a.email}</p>
                  </TableCell>
                  <TableCell>{a.faculty_name}</TableCell>
                  <TableCell>
                    <p>{a.qualification}</p>
                    <p className="text-caption text-text-muted">{a.grade}</p>
                  </TableCell>
                  <TableCell className="whitespace-nowrap tabular-nums">{longDate(a.submitted_at)}</TableCell>
                  <TableCell><Badge className="whitespace-nowrap" variant={APPLICATION_STATUS_VARIANTS[a.status]}>{APPLICATION_STATUS_LABELS[a.status]}</Badge></TableCell>
                  <TableCell className="text-right">
                    <Button variant="outline" size="sm" aria-label={`Open the application of ${a.full_name}`} onClick={() => setOpenId(a.id)}>Open</Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Card>
      )}
      {data && <Pager page={page} size={PAGE} total={data.total} onChange={setPage} />}
      {openId !== null && <ApplicationDialog key={openId} applicationId={openId} onClose={() => setOpenId(null)} />}
    </>
  );
};

/** Admin: admission rounds and the applications in them. */
const AdmissionsPage: React.FC = () => {
  const [chosen, setChosen] = useState<number | null>(null);
  const [editing, setEditing] = useState<{ round: AdmissionRound | null } | null>(null);
  const query = useQuery({ queryKey: ['admissions', 'rounds'], queryFn: api.admissions.getRounds });
  const rounds = query.data?.rounds ?? [];
  const round = rounds.find((r) => r.id === chosen) ?? rounds.find((r) => r.state === 'open') ?? rounds[0];
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-page-title text-text-primary">Admissions</h1>
          <p className="text-body text-text-muted">People apply on the website. Here you decide and make the accepted ones students.</p>
        </div>
        <Button onClick={() => setEditing({ round: null })}><Add16Regular aria-hidden /> New round</Button>
      </div>
      {query.isError ? (
        <ErrorState title="Couldn't load the admission rounds" message={query.error.message} onRetry={() => void query.refetch()} />
      ) : query.isPending ? (
        <Skeleton className="h-64 w-full" />
      ) : !round ? (
        <EmptyState title="No admission rounds yet" description="Add one with its dates and faculties. People can then apply on the website." />
      ) : (
        <>
          <Card className="space-y-4 p-4">
            <div className="flex flex-wrap items-end gap-3">
              <div className="w-full space-y-1.5 sm:w-72">
                <Label htmlFor="admission-round">Round</Label>
                <SelectField id="admission-round" value={round.id} onChange={(value) => setChosen(Number(value))} options={rounds.map((r) => ({ value: r.id, label: r.name }))} />
              </div>
              <Button variant="outline" onClick={() => setEditing({ round })}>Change round</Button>
              <p className="basis-full text-body text-text-secondary">{when(round)}. Classes start on {longDate(round.starts_on)}.</p>
            </div>
            <ul className="grid gap-x-6 gap-y-1 sm:grid-cols-2">
              {round.faculties.map((f) => (
                <li key={f.faculty_id} className="flex justify-between gap-3 text-body">
                  <span className="min-w-0 break-words text-text-primary">{f.faculty_name}</span>
                  <span className="shrink-0 tabular-nums text-text-secondary">
                    {f.seats === null ? `${f.taken} accepted, no limit` : `${f.taken} of ${f.seats} seats taken`}
                  </span>
                </li>
              ))}
            </ul>
            <EnrollAll key={round.id} roundId={round.id} accepted={round.counts.accepted} />
          </Card>
          <Applications key={round.id} round={round} />
        </>
      )}
      {editing && (
        <RoundDialog
          round={editing.round}
          onClose={() => setEditing(null)}
          onSaved={(id) => {
            setChosen(id);
            setEditing(null);
          }}
        />
      )}
    </div>
  );
};

export default AdmissionsPage;
