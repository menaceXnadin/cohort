import React, { useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowLeft16Regular, Print16Regular } from '@fluentui/react-icons';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { ErrorState } from '@/components/feedback/ErrorState';
import UniversityHead from '@/components/university/UniversityHead';

/** Print with the light colours, whatever theme is on screen. */
const usePrintInLight = () =>
  useEffect(() => {
    const root = document.documentElement;
    let dark = false;
    const before = () => {
      if (!root.classList.contains('dark')) return;
      dark = true;
      root.classList.remove('dark');
    };
    const after = () => {
      if (dark) root.classList.add('dark');
      dark = false;
    };
    window.addEventListener('beforeprint', before);
    window.addEventListener('afterprint', after);
    return () => {
      window.removeEventListener('beforeprint', before);
      window.removeEventListener('afterprint', after);
    };
  }, []);

interface PrintPageProps {
  /** Page to go back to. */
  back: string;
  query: { data?: unknown; isError: boolean; error: Error | null; refetch: () => unknown };
  /** The sheets of paper; use `PrintSheet`. */
  children: React.ReactNode;
}

/** A page outside the app shell that holds only a document, with buttons to go back and print. */
export const PrintPage: React.FC<PrintPageProps> = ({ back, query, children }) => {
  const navigate = useNavigate();
  usePrintInLight();
  return (
    <div className="min-h-screen bg-surface-canvas px-4 py-6 print:bg-surface-default print:p-0">
      <div className="mx-auto max-w-4xl space-y-4">
        <div className="flex justify-between gap-3 print:hidden">
          <Button variant="ghost" onClick={() => navigate(back)}>
            <ArrowLeft16Regular aria-hidden /> Back
          </Button>
          <Button disabled={!query.data} onClick={() => window.print()}>
            <Print16Regular aria-hidden /> Print or save as PDF
          </Button>
        </div>
        {query.isError ? (
          <ErrorState title="Couldn't load the document" message={query.error?.message} onRetry={() => void query.refetch()} />
        ) : !query.data ? (
          <Skeleton className="h-96 w-full" />
        ) : (
          children
        )}
      </div>
    </div>
  );
};

/** One document. Several on a page each start on new paper. */
export const PrintSheet: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <article className="space-y-6 rounded-lg border border-border-subtle bg-surface-default p-8 text-text-primary print:border-0 print:p-0 print:[&:not(:last-child)]:break-after-page">
    <UniversityHead />
    {children}
  </article>
);

/** Labelled facts in the head of a document. */
export const PrintFacts: React.FC<{ items: [label: string, value: string][] }> = ({ items }) => (
  <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
    {items.map(([label, value]) => (
      <div key={label}>
        <dt className="text-caption text-text-muted">{label}</dt>
        <dd className="text-body-strong">{value}</dd>
      </div>
    ))}
  </dl>
);
