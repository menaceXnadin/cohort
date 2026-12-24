import React, { useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import StudentSidebar from '@/components/StudentSidebar';
import MaterialRow from '@/components/materials/MaterialRow';
import { Badge } from '@/components/ui/badge';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { EmptyState } from '@/components/feedback/EmptyState';
import { ErrorState } from '@/components/feedback/ErrorState';
import { SelectField } from '@/components/fluent/fields';
import { api } from '@/integrations/api/client';
import { refToText } from '@/lib/classRef';

const StudentMaterialsPage: React.FC = () => {
  const [term, setTerm] = useState('');
  const query = useQuery({
    queryKey: ['materials', 'me', term],
    queryFn: () => api.materials.getMine(term || undefined),
    placeholderData: keepPreviousData,
  });
  const data = query.data;
  const shared = data?.subjects.filter((s) => s.materials.length > 0) ?? [];
  const empty = data?.subjects.filter((s) => s.materials.length === 0) ?? [];
  return (
    <StudentSidebar>
      <div className="mx-auto w-full max-w-5xl space-y-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-page-title text-text-primary">Course materials</h1>
            <p className="text-body text-text-muted">What your teachers shared with your class.</p>
          </div>
          {data && data.terms.length > 1 && (
            <SelectField
              aria-label="Term"
              className="w-full sm:w-56"
              value={term || data.term_id}
              onChange={setTerm}
              options={data.terms.map((t) => ({ value: t.id, label: t.name }))}
            />
          )}
        </div>
        {query.isError ? (
          <ErrorState title="Couldn't load the materials" message={query.error.message} onRetry={() => void query.refetch()} />
        ) : !data ? (
          <Skeleton className="h-64 w-full" />
        ) : shared.length === 0 ? (
          <EmptyState title="No materials yet" description="Slides, notes and links appear here when a teacher shares them." />
        ) : (
          <>
            {shared.map((s) => (
              <Card key={refToText(s)} className="overflow-hidden">
                <div className="border-b border-border-subtle px-5 py-3">
                  <h2 className="text-subheading text-text-primary">
                    {s.subject_name} {s.retake && <Badge variant="secondary">Retake</Badge>}
                  </h2>
                  <p className="text-caption text-text-muted">{s.subject_code}</p>
                </div>
                <ul className="divide-y divide-border-subtle">
                  {s.materials.map((m) => <MaterialRow key={m.id} material={m} />)}
                </ul>
              </Card>
            ))}
            {empty.length > 0 && (
              <p className="text-caption text-text-muted">Nothing shared yet in {empty.map((s) => s.subject_name).join(', ')}.</p>
            )}
          </>
        )}
      </div>
    </StudentSidebar>
  );
};

export default StudentMaterialsPage;
