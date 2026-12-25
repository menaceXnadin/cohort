import React, { useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { ArrowLeft16Regular, Print16Regular, Warning16Regular } from '@fluentui/react-icons';
import { MessageBar } from '@/components/attendance-admin/shared';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import FluentRoot from '@/components/fluent/FluentRoot';
import { DateField, SelectField } from '@/components/fluent/fields';
import { CardBack, CardFront, type CardKind } from '@/components/idcards/IdCard';
import Pager from '@/components/leave/Pager';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { useUniversity } from '@/hooks/useUniversity';
import { api } from '@/integrations/api/client';

const PAGE = 50;
const SEMESTERS = Array.from({ length: 8 }, (_, i) => ({ value: i + 1, label: `Semester ${i + 1}` }));
const LAYOUTS = [
  { value: 'sheet', label: 'A4 paper, 5 people on a page' },
  { value: 'printer', label: 'Card printer, front and back' },
];
const PAPER: Record<string, string> = {
  sheet: '@page { size: A4 portrait; margin: 8mm; }',
  printer: '@page { size: 85.6mm 54mm; margin: 0; }',
};

/** Admin: ID cards to print, of a class (`?faculty=&semester=`), one student (`?student=`), the staff, or one of them (`?staff=`). */
const IdCardsPage: React.FC<{ kind: CardKind }> = ({ kind }) => {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const [layout, setLayout] = useState('sheet');
  const [until, setUntil] = useState('');
  const [page, setPage] = useState(0);
  const isStudent = kind === 'student';
  const one = Number(params.get(kind)) || undefined;
  const faculty = Number(params.get('faculty')) || undefined;
  const semester = Number(params.get('semester')) || undefined;
  const chosen = !isStudent || !!one || (!!faculty && !!semester);

  const university = useUniversity();
  const faculties = useQuery({ queryKey: ['faculties'], queryFn: () => api.faculties.getAll(), enabled: isStudent && !one });
  const query = useQuery({
    queryKey: ['id-cards', kind, one, faculty, semester, page],
    queryFn: () => {
      const range = { skip: page * PAGE, limit: PAGE };
      if (!isStudent) return api.idCards.getStaff({ staff_id: one, ...range });
      return api.idCards.getStudents(one ? { student_id: one, ...range } : { faculty_id: faculty, semester, ...range });
    },
    enabled: chosen,
  });
  const data = query.data;
  const u = university.data;
  const validUntil = until || data?.suggested_until || '';
  const choose = (name: string, value: string) => {
    setPage(0);
    setParams((old) => {
      old.set(name, value);
      return old;
    }, { replace: true });
  };
  const back = isStudent ? '/app/students' : one ? `/app/staff?staff=${one}` : '/app/staff';
  const missing = data?.without_photo;
  const failed = university.error ?? query.error;

  return (
    <FluentRoot>
      <style>{PAPER[layout]}</style>
      <div className="min-h-screen bg-surface-canvas px-4 py-6 print:min-h-0 print:bg-transparent print:p-0">
        <div className="mx-auto max-w-4xl space-y-4 print:hidden">
          <div className="flex justify-between gap-3">
            <Button variant="ghost" onClick={() => navigate(back)}><ArrowLeft16Regular aria-hidden /> Back</Button>
            <Button disabled={!u || !data?.cards.length} onClick={() => window.print()}><Print16Regular aria-hidden /> Print or save as PDF</Button>
          </div>
          <h1 className="text-page-title text-text-primary">{isStudent ? 'Student ID cards' : 'Staff ID cards'}</h1>
          <Card className="grid gap-4 p-4 sm:grid-cols-2">
            {isStudent && !one && (
              <>
                <div className="space-y-1.5">
                  <Label htmlFor="cards-faculty">Faculty</Label>
                  <SelectField
                    id="cards-faculty" value={faculty} placeholder="Choose a faculty" onChange={(v) => choose('faculty', v)}
                    options={(faculties.data ?? []).map((f) => ({ value: f.id, label: f.name }))}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="cards-semester">Semester</Label>
                  <SelectField id="cards-semester" value={semester} placeholder="Choose a semester" onChange={(v) => choose('semester', v)} options={SEMESTERS} />
                </div>
              </>
            )}
            <div className="space-y-1.5">
              <Label htmlFor="cards-until">Valid until</Label>
              <DateField id="cards-until" value={validUntil} min={data?.issued_on} onChange={setUntil} required />
              {!isStudent && <p className="text-caption text-text-muted">Or until the contract ends, if that is earlier.</p>}
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="cards-layout">Print on</Label>
              <SelectField id="cards-layout" value={layout} onChange={setLayout} options={LAYOUTS} />
              <p className="text-caption text-text-muted">Print at 100% size, without margins added by the printer.</p>
            </div>
          </Card>
          {u && !u.name && (
            <MessageBar tone="warning" icon={<Warning16Regular />}>
              The cards don&apos;t name the university yet. <Link className="font-semibold text-brand-foreground underline" to="/app/settings?tab=university">Add its name and logo</Link>
            </MessageBar>
          )}
          {missing && missing.total > 0 && (
            <MessageBar tone="warning" icon={<Warning16Regular />}>
              <p className="font-semibold">{missing.total === 1 ? '1 person gets no card, because the photo is missing' : `${missing.total.toLocaleString()} people get no card, because their photos are missing`}</p>
              <p className="mt-0.5 break-words">
                {missing.people.map((p) => `${p.name} (${p.number})`).join(', ')}
                {missing.total > missing.people.length && ` and ${(missing.total - missing.people.length).toLocaleString()} more`}
              </p>
            </MessageBar>
          )}
          {failed ? (
            <ErrorState
              title="Couldn't load the cards" message={failed.message}
              onRetry={() => {
                void university.refetch();
                if (chosen) void query.refetch();
              }}
            />
          ) : !chosen ? (
            <EmptyState title="Choose a class" description="Its students with a photo each get a card." />
          ) : !data || !u ? (
            <Skeleton className="h-96 w-full" />
          ) : data.total === 0 && !missing?.total ? (
            <EmptyState
              title="Nobody to make a card for"
              description={isStudent ? 'Cards are for students who study here now.' : 'Cards are for people with a contract that is running or starts later.'}
            />
          ) : (
            data.total > PAGE && <Pager page={page} size={PAGE} total={data.total} onChange={setPage} />
          )}
        </div>
        {data && u && data.cards.length > 0 && (
          <div className="mx-auto mt-4 w-fit max-w-full overflow-x-auto print:m-0 print:overflow-visible">
            {data.cards.map((card) => {
              const props = { card, kind, university: u, issuedOn: data.issued_on, validUntil: card.ends_on && card.ends_on < validUntil ? card.ends_on : validUntil };
              return layout === 'sheet' ? (
                // Front and back side by side: cut out both, or fold between them
                <div key={card.id} className="mb-[2.4mm] flex w-max break-inside-avoid print:[&:nth-child(5n)]:mb-0 print:[&:nth-child(5n):not(:last-child)]:break-after-page">
                  <CardFront {...props} />
                  <CardBack {...props} />
                </div>
              ) : (
                <div key={card.id} className="mb-[2.4mm] flex w-max print:mb-0 print:block print:[&>*]:rounded-none print:[&>*]:border-0 print:[&>*]:break-after-page print:[&:last-child>*:last-child]:break-after-auto">
                  <CardFront {...props} />
                  <CardBack {...props} />
                </div>
              );
            })}
          </div>
        )}
      </div>
    </FluentRoot>
  );
};

export default IdCardsPage;
