import React from 'react';
import ImportPeopleDialog, { type ImportKind } from '@/components/people/ImportPeopleDialog';
import { api, type StudentImportCheck, type StudentImportResult } from '@/integrations/api/client';

const STUDENTS: ImportKind<StudentImportCheck, StudentImportResult> = {
  one: 'student',
  many: 'students',
  columns: ['full_name', 'email', 'faculty', 'semester', 'student_id', 'batch', 'phone_number', 'emergency_contact', 'enrolled_on'],
  help: (
    <>
      Each line needs <strong>full_name</strong>, <strong>email</strong>, <strong>faculty</strong> (name or code) and <strong>semester</strong>. You can also
      give student_id, batch, phone_number, emergency_contact and enrolled_on (2026-09-13). Without a student ID, the next free one is used.
    </>
  ),
  check: (csv) => api.students.checkImport(csv),
  run: (csv, expected) => api.students.runImport(csv, expected),
  groups: ({ classes }) => ({
    head: ['Faculty', 'Semester', 'New students'],
    rows: classes.map((c) => [c.faculty, c.semester, c.students]),
  }),
  sample: ({ sample }) => sample.map((s) => ({
    line: s.line,
    name: s.full_name,
    details: `${s.email} · ${s.faculty}, semester ${s.semester} · batch ${s.batch} · ${s.student_id ?? 'new student ID'}`,
  })),
  links: ({ accounts }) => [
    ['student_id', 'full_name', 'email', 'faculty', 'semester', 'set_password_link'],
    ...accounts.map((a) => [a.student_id, a.full_name, a.email, a.faculty, a.semester, a.setup_url]),
  ],
  next: 'Next, use "Add photos" to give each student a recent photo. They need it to register their face.',
};

const ImportStudentsDialog: React.FC<{ onClose: () => void; onImported: () => void }> = (props) => (
  <ImportPeopleDialog kind={STUDENTS} {...props} />
);

export default ImportStudentsDialog;
