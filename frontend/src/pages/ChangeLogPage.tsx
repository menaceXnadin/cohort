import React, { useEffect, useState } from 'react';
import { useInfiniteQuery } from '@tanstack/react-query';
import { ChevronDown16Regular, ChevronRight16Regular } from '@fluentui/react-icons';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { api, type AuditEntry } from '@/integrations/api/client';
import { PERMISSIONS } from '@/lib/permissions';
import { DateField } from '@/components/fluent/fields';

const ALL = 'all';

const ENTITY_LABELS: Record<string, string> = {
  user: 'Accounts',
  student: 'Students',
  teacher: 'Teachers',
  admin: 'Administrators',
  faculty: 'Faculties',
  subject: 'Subjects',
  class_schedule: 'Timetable',
  term: 'Terms',
  academic_event: 'Calendar events',
  event_session: 'Event sessions',
  result_sheet: 'Result sheets',
  student_result: 'Marks',
  subject_retake: 'Retakes',
  exam: 'Exams',
  exam_room: 'Exam rooms',
  exam_room_booking: 'Rooms of exams',
  exam_decision: 'Permission to sit exams',
  course_material: 'Course materials',
  assignment: 'Assignments',
  assignment_mark: 'Assignment marks',
  fee: 'Fees',
  fee_charge: 'Fee entries of one student',
  fee_payment: 'Payments',
  book: 'Library books',
  book_copy: 'Copies of library books',
  hostel: 'Hostels',
  hostel_room: 'Hostel rooms',
  hostel_stay: 'Hostel places of students',
  hostel_bill: 'Hostel fees',
  staff: 'Staff records',
  staff_contract: 'Contracts of staff',
  pay_run: 'Salaries',
  pay_extra: 'One-off pay',
  guardian_link: 'Guardians of students',
  admission_round: 'Admission rounds',
  admission_place: 'Seats in admission rounds',
  application: 'Applications',
  setting: 'Settings',
  attendance_threshold: 'Attendance bands',
};

const ACTION_LABELS: Record<string, string> = {
  created: 'Added',
  updated: 'Changed',
  deleted: 'Deleted',
  deactivated: 'Deactivated',
  reactivated: 'Reactivated',
  password_changed: 'Password changed',
  reset_link_issued: 'Reset link issued',
  charged: 'Class charged',
  charges_undone: 'Charges taken back',
};

const ACTION_VARIANT: Record<string, React.ComponentProps<typeof Badge>['variant']> = {
  created: 'success',
  reactivated: 'success',
  deleted: 'destructive',
  deactivated: 'warning',
};

type Names = Record<string, Record<string, string>>;

/** `faculty_id` → `Faculty`, `start_time` → `Start time`. */
const fieldLabel = (field: string) => {
  const words = field.replace(/_id$/, '').replace(/_/g, ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
};

const valueText = (field: string, value: unknown, names: Names): string => {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  if (names[field]) return names[field][String(value)] ?? `#${value}`;
  if (field === 'permissions' && Array.isArray(value)) {
    return value.map((name) => PERMISSIONS.find((p) => p.name === name)?.label ?? String(name)).join(', ') || 'None';
  }
  return typeof value === 'object' ? JSON.stringify(value) : String(value);
};

const Changes: React.FC<{ entry: AuditEntry; names: Names }> = ({ entry, names }) => (
  <dl className="grid gap-x-6 gap-y-2 sm:grid-cols-[12rem_minmax(0,1fr)]">
    {Object.entries(entry.changes ?? {}).map(([field, change]) => (
      <React.Fragment key={field}>
        <dt className="text-caption text-text-muted">{fieldLabel(field)}</dt>
        <dd className="break-words text-body text-text-primary">
          {'old' in change && 'new' in change ? (
            <>
              <span className="text-text-muted line-through">{valueText(field, change.old, names)}</span>
              <span className="sr-only"> changed to </span>
              <span aria-hidden> → </span>
              {valueText(field, change.new, names)}
            </>
          ) : (
            valueText(field, 'new' in change ? change.new : change.old, names)
          )}
        </dd>
      </React.Fragment>
    ))}
  </dl>
);

const EntryRow: React.FC<{ entry: AuditEntry; names: Names }> = ({ entry, names }) => {
  const [open, setOpen] = useState(false);
  const expandable = Object.keys(entry.changes ?? {}).length > 0;
  return (
    <>
      <TableRow>
        <TableCell className="whitespace-nowrap text-text-muted tabular-nums">
          {new Date(entry.created_at).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })}
        </TableCell>
        <TableCell>{entry.actor_name}</TableCell>
        <TableCell>
          <Badge variant={ACTION_VARIANT[entry.action] ?? 'secondary'} className="whitespace-nowrap">
            {ACTION_LABELS[entry.action] ?? entry.action}
          </Badge>
        </TableCell>
        <TableCell className="min-w-56 text-text-primary">{entry.summary}</TableCell>
        <TableCell className="text-right">
          {expandable && (
            <Button
              variant="ghost"
              size="sm"
              aria-expanded={open}
              aria-label={`Details: ${entry.summary}`}
              onClick={() => setOpen((v) => !v)}
            >
              {open ? <ChevronDown16Regular aria-hidden /> : <ChevronRight16Regular aria-hidden />}
              Details
            </Button>
          )}
        </TableCell>
      </TableRow>
      {open && (
        <TableRow>
          <TableCell colSpan={5} className="bg-surface-subtle p-4">
            <Changes entry={entry} names={names} />
          </TableCell>
        </TableRow>
      )}
    </>
  );
};

const FilterSelect: React.FC<{
  id: string;
  label: string;
  allLabel: string;
  options: Record<string, string>;
  value: string;
  onChange: (value: string) => void;
}> = ({ id, label, allLabel, options, value, onChange }) => (
  <div className="space-y-1.5">
    <Label htmlFor={id}>{label}</Label>
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger id={id}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={ALL}>{allLabel}</SelectItem>
        {Object.entries(options).map(([key, text]) => (
          <SelectItem key={key} value={key}>{text}</SelectItem>
        ))}
      </SelectContent>
    </Select>
  </div>
);

const NO_FILTERS = { entityType: ALL, action: ALL, from: '', to: '' };

/** Admin page: who changed people, settings, terms, timetables and events. Read-only. */
const ChangeLogPage: React.FC = () => {
  const [filters, setFilters] = useState(NO_FILTERS);
  const [search, setSearch] = useState('');
  const [q, setQ] = useState('');
  const set = (change: Partial<typeof NO_FILTERS>) => setFilters((f) => ({ ...f, ...change }));

  useEffect(() => {
    const timer = setTimeout(() => setQ(search.trim()), 300);
    return () => clearTimeout(timer);
  }, [search]);

  const query = useInfiniteQuery({
    queryKey: ['audit-log', filters, q],
    queryFn: ({ pageParam }) =>
      api.auditLog.list({
        entity_type: filters.entityType === ALL ? undefined : filters.entityType,
        action: filters.action === ALL ? undefined : filters.action,
        from: filters.from || undefined,
        to: filters.to || undefined,
        q: q || undefined,
        before_id: pageParam ?? undefined,
      }),
    initialPageParam: null as number | null,
    getNextPageParam: (page) => page.next_before_id,
    staleTime: 0,
  });
  const pages = query.data?.pages ?? [];
  const isFiltered = q !== '' || JSON.stringify(filters) !== JSON.stringify(NO_FILTERS);

  return (
    <div className="mx-auto w-full max-w-6xl space-y-4">
      <div>
        <h1 className="text-page-title text-text-primary">Change log</h1>
        <p className="mt-1 text-body text-text-muted">
          Who changed people, settings, terms, timetables and events. Attendance corrections are recorded separately, on
          each attendance record.
        </p>
      </div>

      <Card className="grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-5">
        <div className="space-y-1.5">
          <Label htmlFor="log-search">Search</Label>
          <Input
            id="log-search"
            type="search"
            maxLength={100}
            placeholder="Name, ID or email"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <FilterSelect
          id="log-entity"
          label="Area"
          allLabel="Everything"
          options={ENTITY_LABELS}
          value={filters.entityType}
          onChange={(entityType) => set({ entityType })}
        />
        <FilterSelect
          id="log-action"
          label="Action"
          allLabel="All actions"
          options={ACTION_LABELS}
          value={filters.action}
          onChange={(action) => set({ action })}
        />
        <div className="space-y-1.5">
          <Label htmlFor="log-from">From</Label>
          <DateField
            id="log-from"
            max={filters.to || undefined}
            value={filters.from}
            onChange={(v) => set({ from: v })}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="log-to">To</Label>
          <DateField
            id="log-to"
            min={filters.from || undefined}
            value={filters.to}
            onChange={(v) => set({ to: v })}
          />
        </div>
      </Card>

      {query.isPending ? (
        <Card className="space-y-3 p-4" aria-busy="true" aria-label="Loading changes">
          {Array.from({ length: 6 }, (_, i) => (
            <Skeleton key={i} className="h-9 w-full" />
          ))}
        </Card>
      ) : query.isError && pages.length === 0 ? (
        <ErrorState title="Couldn't load the change log" message={query.error.message} onRetry={() => query.refetch()} />
      ) : pages[0]?.items.length === 0 ? (
        <EmptyState
          title={isFiltered ? 'No matching changes' : 'No changes yet'}
          description={isFiltered ? 'Try a wider date range or fewer filters.' : 'Changes appear here as people make them.'}
          isFiltered={isFiltered}
          actionLabel={isFiltered ? 'Clear filters' : undefined}
          onAction={() => {
            setFilters(NO_FILTERS);
            setSearch('');
          }}
        />
      ) : (
        <Card className="overflow-hidden">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>When</TableHead>
                <TableHead>Who</TableHead>
                <TableHead>Action</TableHead>
                <TableHead>What</TableHead>
                <TableHead>
                  <span className="sr-only">Details</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {pages.flatMap((page) =>
                page.items.map((entry) => <EntryRow key={entry.id} entry={entry} names={page.names} />)
              )}
            </TableBody>
          </Table>
          {query.hasNextPage && (
            <div className="flex justify-center border-t border-border-subtle p-3">
              <Button variant="outline" disabled={query.isFetchingNextPage} onClick={() => query.fetchNextPage()}>
                {query.isFetchingNextPage ? 'Loading…' : 'Show older changes'}
              </Button>
            </div>
          )}
        </Card>
      )}
    </div>
  );
};

export default ChangeLogPage;
