import React, { useRef, useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { ArrowDownload20Regular, CheckmarkCircle20Filled, DocumentArrowUp20Regular, ErrorCircle20Filled } from '@fluentui/react-icons';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { useEmailEnabled } from '@/hooks/useEmailEnabled';
import type { ImportCheck, ImportResult } from '@/integrations/api/client';
import { downloadCsv } from '@/lib/csv';

const MAX_BYTES = 2_000_000;

/** What differs between importing students and importing teachers. */
export interface ImportKind<C extends ImportCheck, R extends ImportResult> {
  one: string;
  many: string;
  columns: string[];
  /** What a line needs and may have. */
  help: React.ReactNode;
  check: (csv: string) => Promise<C>;
  run: (csv: string, expected: number) => Promise<R>;
  /** How the new people are divided: a heading for each column, then the rows; the last column is a number. */
  groups: (check: C) => { head: string[]; rows: (string | number)[][] };
  /** One line about each of the first people in the file. */
  sample: (check: C) => { line: number; name: string; details: string }[];
  /** The downloaded file with links. */
  links: (result: R) => (string | number)[][];
  /** What to do after the import. */
  next: React.ReactNode;
}

const counted = (n: number, { one, many }: { one: string; many: string }) => `${n.toLocaleString()} ${n === 1 ? one : many}`;

const readCsv = async (file: File): Promise<string> => {
  if (/\.(xlsx?|ods)$/i.test(file.name)) throw new Error('This is a spreadsheet. In Excel, save it as "CSV UTF-8 (Comma delimited)" and choose that file.');
  if (file.size > MAX_BYTES) throw new Error('The file is larger than 2 MB. Split it into several files.');
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer());
  } catch {
    throw new Error('The file is not saved as UTF-8. In Excel, save it as "CSV UTF-8 (Comma delimited)".');
  }
};

const ErrorNote: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <div role="alert" className="flex items-start gap-2 rounded-md border border-status-error-border bg-status-error-subtle px-3 py-2 text-body text-text-primary">
    <ErrorCircle20Filled className="mt-px shrink-0 text-status-error" aria-hidden />
    <span>{children}</span>
  </div>
);

const Checked = <C extends ImportCheck, R extends ImportResult>({ kind, check, emails }: { kind: ImportKind<C, R>; check: C; emails: boolean }) => {
  const count = (n: number) => counted(n, kind);
  const groups = kind.groups(check);
  return (
    <div className="space-y-4">
      {check.problem_count > 0 ? (
        <>
          <ErrorNote>
            {check.problem_count.toLocaleString()} {check.problem_count === 1 ? 'problem' : 'problems'} found. Correct the file and choose it again; nothing is
            imported until every line is right.
          </ErrorNote>
          <div className="max-h-64 overflow-y-auto rounded-md border border-border-subtle">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="w-20">Line</TableHead>
                  <TableHead>Problem</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {check.problems.map((problem, i) => (
                  <TableRow key={i}>
                    <TableCell className="tabular-nums">{problem.line}</TableCell>
                    <TableCell className="break-words">{problem.message}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
          {check.problem_count > check.problems.length && (
            <p className="text-caption text-text-muted">Only the first {check.problems.length} problems are shown.</p>
          )}
        </>
      ) : (
        <>
          <p className="text-body text-text-primary">
            {check.ready > 0 ? <strong>{count(check.ready)} will be added.</strong> : `Every ${kind.one} in this file is already in Cohort.`}
            {check.ready > 0 && check.existing > 0 && ` ${count(check.existing)} already in Cohort will be left as they are.`}
            {check.ready > 0 && emails && ` Each new ${kind.one} gets an email with a link to choose a password.`}
          </p>
          {groups.rows.length > 0 && (
            <div className="max-h-48 overflow-y-auto rounded-md border border-border-subtle">
              <Table>
                <TableHeader>
                  <TableRow>
                    {groups.head.map((title, i) => (
                      <TableHead key={title} className={i === groups.head.length - 1 ? 'text-right' : undefined}>{title}</TableHead>
                    ))}
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {groups.rows.map((row) => (
                    <TableRow key={row.slice(0, -1).join('-')}>
                      {row.map((cell, i) => (
                        <TableCell key={i} className={i === row.length - 1 ? 'text-right tabular-nums' : 'tabular-nums'}>{cell.toLocaleString()}</TableCell>
                      ))}
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
          {kind.sample(check).length > 0 && (
            <div>
              <h3 className="mb-1.5 text-body-strong text-text-primary">First lines of the file</h3>
              <ul className="divide-y divide-border-subtle rounded-md border border-border-subtle">
                {kind.sample(check).slice(0, 3).map((s) => (
                  <li key={s.line} className="px-3 py-2">
                    <p className="text-body text-text-primary">{s.name}</p>
                    <p className="break-words text-caption text-text-muted">
                      {s.details}
                    </p>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
      {check.ignored_columns.length > 0 && (
        <p className="break-words text-caption text-text-muted">Columns that are not used: {check.ignored_columns.join(', ')}</p>
      )}
    </div>
  );
};

/** Choose a CSV file, see what it would do, then add everyone new in it. */
const ImportPeopleDialog = <C extends ImportCheck, R extends ImportResult>({ kind, onClose, onImported }: {
  kind: ImportKind<C, R>;
  onClose: () => void;
  onImported: () => void;
}) => {
  const { one, many } = kind;
  const count = (n: number) => counted(n, kind);
  const downloadLinks = (result: R) => downloadCsv(`${one}-sign-in-links.csv`, kind.links(result));
  const picker = useRef<HTMLInputElement>(null);
  const [fileName, setFileName] = useState('');
  const emails = useEmailEnabled();
  const check = useMutation({
    mutationFn: async (file: File) => {
      const csv = await readCsv(file);
      return { csv, ...(await kind.check(csv)) };
    },
  });
  const run = useMutation({
    mutationFn: ({ csv, ready }: { csv: string; ready: number }) => kind.run(csv, ready),
    onSuccess: (result) => {
      downloadLinks(result); // the links can't be shown again
      onImported();
    },
  });
  const checked = check.data;
  const result = run.data;
  const busy = check.isPending || run.isPending;
  const error = check.error ?? run.error;

  const choose = (file: File | undefined) => {
    if (!file) return;
    setFileName(file.name);
    run.reset();
    check.mutate(file);
  };

  return (
    <Dialog open onOpenChange={(open) => !open && !run.isPending && onClose()}>
      <DialogContent className="max-h-[90dvh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{result ? `${many[0].toUpperCase()}${many.slice(1)} added` : `Import ${many}`}</DialogTitle>
          <DialogDescription>
            {result ? `Each ${one} sets their own password before signing in.` : `Add many ${many} from a CSV file. You see what will happen before anything is saved.`}
          </DialogDescription>
        </DialogHeader>

        {result ? (
          <div className="space-y-3 text-body text-text-primary">
            <p className="flex items-start gap-2">
              <CheckmarkCircle20Filled className="mt-px shrink-0 text-status-success" aria-hidden />
              <strong>{count(result.created)} added.</strong>
            </p>
            <p>
              {emails && `Each ${one} gets a link by email. `}
              A file with one sign-in link per {one} was downloaded{emails && ', for those whose email doesn\'t arrive'}. Give each {one} only their own link: whoever has it can set the password. The links work
              once, until {new Date(result.links_expire_at).toLocaleDateString(undefined, { dateStyle: 'long' })}.
            </p>
            <p>{kind.next}</p>
            <p className="text-text-secondary">
              The links can&apos;t be shown again after you close this. If one is lost or runs out, the {one} can use &quot;Forgot password&quot;.
            </p>
          </div>
        ) : (
          <div className="space-y-4">
            <div className="space-y-2 rounded-md bg-surface-subtle p-4 text-body text-text-secondary">
              <p>
                {kind.help}
              </p>
              <Button variant="outline" size="sm" onClick={() => downloadCsv(`${many}-template.csv`, [kind.columns])}>
                <ArrowDownload20Regular aria-hidden />
                Download an empty file
              </Button>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              {/* Opens the system's file window; the browser's own file control is never shown */}
              <input
                ref={picker}
                type="file"
                accept=".csv,text/csv"
                className="hidden"
                aria-label="CSV file"
                onChange={(e) => {
                  choose(e.target.files?.[0]);
                  e.target.value = ''; // so the same file can be chosen again after a correction
                }}
              />
              <Button variant={checked ? 'outline' : 'default'} disabled={busy} onClick={() => picker.current?.click()}>
                <DocumentArrowUp20Regular aria-hidden />
                {fileName ? 'Choose another file' : 'Choose a CSV file'}
              </Button>
              {fileName && (
                <span className="min-w-0 break-all text-body text-text-secondary" aria-live="polite">
                  {fileName}
                  {check.isPending && ': checking…'}
                </span>
              )}
            </div>
            {error && <ErrorNote>{error.message}</ErrorNote>}
            {checked && !run.error && <Checked kind={kind} check={checked} emails={emails} />}
          </div>
        )}

        <DialogFooter className="gap-2">
          {result ? (
            <>
              <Button variant="outline" onClick={() => downloadLinks(result)}>
                <ArrowDownload20Regular aria-hidden />
                Download the links again
              </Button>
              <Button onClick={onClose}>Done</Button>
            </>
          ) : (
            <>
              <Button variant="outline" disabled={run.isPending} onClick={onClose}>
                Cancel
              </Button>
              {checked && checked.ready > 0 && checked.problem_count === 0 && !run.error && (
                <Button disabled={busy} onClick={() => run.mutate(checked)}>
                  {run.isPending ? 'Adding…' : `Add ${count(checked.ready)}`}
                </Button>
              )}
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default ImportPeopleDialog;
