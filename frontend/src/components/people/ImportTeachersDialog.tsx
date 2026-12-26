import React from 'react';
import { api, type TeacherImportCheck, type TeacherImportResult } from '@/integrations/api/client';
import ImportPeopleDialog, { type ImportKind } from './ImportPeopleDialog';

const TEACHERS: ImportKind<TeacherImportCheck, TeacherImportResult> = {
  one: 'teacher',
  many: 'teachers',
  columns: ['full_name', 'email', 'teacher_id', 'faculty', 'department', 'phone_number', 'office_location'],
  help: (
    <>
      Each line needs <strong>full_name</strong> and <strong>email</strong>. You can also give teacher_id, faculty (name or code), department, phone_number and
      office_location. Without a teacher ID, the next free one is used.
    </>
  ),
  check: (csv) => api.teachers.checkImport(csv),
  run: (csv, expected) => api.teachers.runImport(csv, expected),
  groups: ({ faculties }) => ({
    head: ['Faculty', 'New teachers'],
    rows: faculties.map((f) => [f.faculty ?? 'No faculty', f.teachers]),
  }),
  sample: ({ sample }) => sample.map((t) => ({
    line: t.line,
    name: t.full_name,
    details: [t.email, t.faculty, t.department, t.teacher_id ?? 'new teacher ID'].filter(Boolean).join(' · '),
  })),
  links: ({ accounts }) => [
    ['teacher_id', 'full_name', 'email', 'faculty', 'set_password_link'],
    ...accounts.map((a) => [a.teacher_id, a.full_name, a.email, a.faculty ?? '', a.setup_url]),
  ],
  next: 'Next, choose the classes each teacher takes, with "Manage Subject Assignments" in the list.',
};

const ImportTeachersDialog: React.FC<{ onClose: () => void; onImported: () => void }> = (props) => (
  <ImportPeopleDialog kind={TEACHERS} {...props} />
);

export default ImportTeachersDialog;
