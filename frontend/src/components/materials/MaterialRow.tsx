import React from 'react';
import { useMutation } from '@tanstack/react-query';
import { ArrowDownload16Regular, Document24Regular, Link24Regular, Open16Regular } from '@fluentui/react-icons';
import { Button, buttonVariants } from '@/components/ui/button';
import { useToast } from '@/hooks/use-toast';
import { api, type CourseMaterial } from '@/integrations/api/client';
import { fileSize, saveFile } from './files';

/** One material: what it is, and the button that opens it. `children` are extra buttons for staff. */
const MaterialRow: React.FC<{ material: CourseMaterial; children?: React.ReactNode }> = ({ material: m, children }) => {
  const { toast } = useToast();
  const download = useMutation({
    mutationFn: () => api.materials.download(m.id),
    onSuccess: (file) => saveFile(file, m.file_name ?? m.title),
    onError: (error: Error) => toast({ title: "Couldn't download the file", description: error.message, variant: 'destructive' }),
  });
  const added = new Date(m.created_at).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
  return (
    <li className="flex flex-col gap-3 px-5 py-3 sm:flex-row sm:items-center">
      <div className="flex min-w-0 flex-1 items-start gap-3">
        <span className="mt-0.5 shrink-0 text-brand-foreground" aria-hidden>
          {m.url ? <Link24Regular /> : <Document24Regular />}
        </span>
        <div className="min-w-0">
          <p className="break-words text-body-strong text-text-primary">{m.title}</p>
          {m.description && <p className="whitespace-pre-line break-words text-body text-text-secondary">{m.description}</p>}
          <p className="break-all text-caption text-text-muted">
            {m.url ? m.url : `${m.file_name} · ${fileSize(m.size_bytes ?? 0)}`}
          </p>
          <p className="text-caption text-text-muted">
            Added {added}
            {m.created_by && ` by ${m.created_by}`}
          </p>
        </div>
      </div>
      <div className="flex shrink-0 flex-wrap gap-2">
        {m.url ? (
          <a
            href={m.url}
            target="_blank"
            rel="noopener noreferrer"
            aria-label={`Open ${m.title} in a new tab`}
            className={buttonVariants({ variant: 'outline', size: 'sm' })}
          >
            <Open16Regular aria-hidden /> Open
          </a>
        ) : (
          <Button variant="outline" size="sm" disabled={download.isPending} aria-label={`Download ${m.title}`} onClick={() => download.mutate()}>
            <ArrowDownload16Regular aria-hidden /> {download.isPending ? 'Downloading…' : 'Download'}
          </Button>
        )}
        {children}
      </div>
    </li>
  );
};

export default MaterialRow;
