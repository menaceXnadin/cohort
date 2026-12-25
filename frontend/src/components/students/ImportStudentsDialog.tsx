import React, { useRef, useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { ArrowDownload20Regular, CheckmarkCircle20Filled, DocumentArrowUp20Regular, ErrorCircle20Filled } from '@fluentui/react-icons';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { useEmailEnabled } from '@/hooks/useEmailEnabled';
import { api, type StudentImportCheck, type StudentImportResult } from '@/integrations/api/client';
import { downloadCsv } from '@/lib/csv';

const MAX_BYTES = 2_000_000;
const COLUMNS = ['full_name', 'email', 'faculty', 'semester', 'student_id', 'batch', 'phone_number', 'emergency_contact', 'enrolled_on'];

const count = (n: number) => `${n.toLocaleString()} ${n === 1 ? 'student' : 'students'}`;

const readCsv = async (file: File): Promise<string> => {
  if (/\.(xlsx?|ods)$/i.test(file.name)) throw new Error('This is a spreadsheet. In Excel, save it as "CSV UTF-8 (Comma delimited)" and choose that file.');
  if (file.size > MAX_BYTES) throw new Error('The file is larger than 2 MB. Split it into several files.');
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer());
  } catch {
    throw new Error('The file is not saved as UTF-8. In Excel, save it as "CSV UTF-8 (Comma delimited)".');
  }
};

const downloadLinks = ({ accounts }: StudentImportResult) =>
  downloadCsv('student-sign-in-links.csv', [
    ['student_id', 'full_name', 'email', 'faculty', 'semester', 'set_password_link'],
    ...accounts.map((a) => [a.student_id, a.full_name, a.email, a.faculty, a.semester, a.setup_url]),
  ]);

const ErrorNote: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <div role="alert" className="flex items-start gap-2 rounded-md border border-status-error-border bg-status-error-subtle px-3 py-2 text-body text-text-primary">
    <ErrorCircle20Filled className="mt-px shrink-0 text-status-error" aria-hidden />
    <span>{children}</span>
  </div>
);

const Checked: React.FC<{ check: StudentImportCheck; emails: boolean }> = ({ check, emails }) => (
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
          {check.ready > 0 ? <strong>{count(check.ready)} will be added.</strong> : 'Every student in this file is already in Cohort.'}
          {check.ready > 0 && check.existing > 0 && ` ${count(check.existing)} already in Cohort will be left as they are.`}
          {check.ready > 0 && emails && ' Each new student gets an email with a link to choose a password.'}
        </p>
        {check.classes.length > 0 && (
          <div className="max-h-48 overflow-y-auto rounded-md border border-border-subtle">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Faculty</TableHead>
                  <TableHead>Semester</TableHead>
                  <TableHead className="text-right">New students</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {check.classes.map((c) => (
                  <TableRow key={`${c.faculty}-${c.semester}`}>
                    <TableCell>{c.faculty}</TableCell>
                    <TableCell className="tabular-nums">{c.semester}</TableCell>
                    <TableCell className="text-right tabular-nums">{c.students.toLocaleString()}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
        {check.sample.length > 0 && (
          <div>
            <h3 className="mb-1.5 text-body-strong text-text-primary">First lines of the file</h3>
            <ul className="divide-y divide-border-subtle rounded-md border border-border-subtle">
              {check.sample.slice(0, 3).map((s) => (
                <li key={s.line} className="px-3 py-2">
                  <p className="text-body text-text-primary">{s.full_name}</p>
                  <p className="break-words text-caption text-text-muted">
                    {s.email} · {s.faculty}, semester {s.semester} · batch {s.batch} · {s.student_id ?? 'new student ID'}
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

/** Choose a CSV file, see what it would do, then add every new student in it. */
const ImportStudentsDialog: React.FC<{ onClose: () => void; onImported: () => void }> = ({ onClose, onImported }) => {
  const picker = useRef<HTMLInputElement>(null);
  const [fileName, setFileName] = useState('');
  const emails = useEmailEnabled();
  const check = useMutation({
    mutationFn: async (file: File) => {
      const csv = await readCsv(file);
      return { csv, ...(await api.students.checkImport(csv)) };
    },
  });
  const run = useMutation({
    mutationFn: ({ csv, ready }: { csv: string; ready: number }) => api.students.runImport(csv, ready),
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
          <DialogTitle>{result ? 'Students added' : 'Import students'}</DialogTitle>
          <DialogDescription>
            {result ? 'Each student sets their own password before signing in.' : 'Add many students from a CSV file. You see what will happen before anything is saved.'}
          </DialogDescription>
        </DialogHeader>

        {result ? (
          <div className="space-y-3 text-body text-text-primary">
            <p className="flex items-start gap-2">
              <CheckmarkCircle20Filled className="mt-px shrink-0 text-status-success" aria-hidden />
              <strong>{count(result.created)} added.</strong>
            </p>
            <p>
              {emails && 'Each student gets a link by email. '}
              A file with one sign-in link per student was downloaded{emails && ', for those whose email doesn\'t arrive'}. Give each student only their own link: whoever has it can set the password. The links work
              once, until {new Date(result.links_expire_at).toLocaleDateString(undefined, { dateStyle: 'long' })}.
            </p>
            <p>Next, use &quot;Add photos&quot; to give each student a recent photo. They need it to register their face.</p>
            <p className="text-text-secondary">
              The links can&apos;t be shown again after you close this. If one is lost or runs out, the student can use &quot;Forgot password&quot;.
            </p>
          </div>
        ) : (
          <div className="space-y-4">
            <div className="space-y-2 rounded-md bg-surface-subtle p-4 text-body text-text-secondary">
              <p>
                Each line needs <strong>full_name</strong>, <strong>email</strong>, <strong>faculty</strong> (name or code) and <strong>semester</strong>. You can also
                give student_id, batch, phone_number, emergency_contact and enrolled_on (2026-09-13). Without a student ID, the next free one is used.
              </p>
              <Button variant="outline" size="sm" onClick={() => downloadCsv('students-template.csv', [COLUMNS])}>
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
            {checked && !run.error && <Checked check={checked} emails={emails} />}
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

export default ImportStudentsDialog;
