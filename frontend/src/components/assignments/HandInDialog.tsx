import React, { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Dismiss16Regular, Document20Regular } from '@fluentui/react-icons';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { fileSize } from '@/components/materials/files';
import { useToast } from '@/hooks/use-toast';
import { api, type MyAssignment, type MyAssignments } from '@/integrations/api/client';
import FilePicker from './FilePicker';
import { showMoment } from './format';

interface HandInDialogProps {
  assignment: MyAssignment;
  limits: Pick<MyAssignments, 'file_types' | 'max_file_size' | 'max_files'>;
  onClose: () => void;
  onDone: () => void;
}

/** Hand in a text and files, or change what was handed in. */
const HandInDialog: React.FC<HandInDialogProps> = ({ assignment: a, limits, onClose, onDone }) => {
  const { toast } = useToast();
  const [text, setText] = useState(a.submission?.text ?? '');
  const [kept, setKept] = useState(a.submission?.files ?? []);
  const [files, setFiles] = useState<File[]>([]);
  const [error, setError] = useState<string | null>(null);
  const send = useMutation({
    mutationFn: () => api.assignments.handIn(a.id, { text: text.trim(), keep: kept.map((f) => f.id), files }),
    onSuccess: () => {
      toast({ title: 'Handed in', description: a.title });
      onDone();
    },
    onError: (e: Error) => setError(e.message),
  });
  const count = kept.length + files.length;
  const add = (chosen: File[]) => {
    const size = [...files, ...chosen].reduce((sum, f) => sum + f.size, 0) + kept.reduce((sum, f) => sum + f.size_bytes, 0);
    if (count + chosen.length > limits.max_files) setError(`Hand in at most ${limits.max_files} files. You can put more in one zip file.`);
    else if (size > limits.max_file_size) setError(`The files together can be at most ${fileSize(limits.max_file_size)}.`);
    else {
      setError(null);
      setFiles([...files, ...chosen]);
    }
  };
  const row = (key: string, name: string, size: number, onRemove: () => void) => (
    <li key={key} className="flex items-center gap-3 px-3 py-2">
      <Document20Regular className="shrink-0 text-brand-foreground" aria-hidden />
      <span className="min-w-0 flex-1 break-all text-body text-text-primary">{name}</span>
      <span className="shrink-0 text-caption text-text-muted">{fileSize(size)}</span>
      <Button type="button" variant="ghost" size="icon-sm" aria-label={`Remove ${name}`} disabled={send.isPending} onClick={onRemove}>
        <Dismiss16Regular aria-hidden />
      </Button>
    </li>
  );

  return (
    <Dialog open onOpenChange={(open) => !open && !send.isPending && onClose()}>
      <DialogContent className="max-h-[90dvh] max-w-lg overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{a.submission ? 'Change your work' : 'Hand in'}</DialogTitle>
          <DialogDescription>
            {a.title} · due {showMoment(a.due_at)}
          </DialogDescription>
        </DialogHeader>
        <form
          id="hand-in-form"
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            setError(null);
            if ((text.trim() || count > 0) && !send.isPending) send.mutate();
          }}
        >
          {a.is_past_due && (
            <p className="rounded-md border border-status-warning-border bg-status-warning-subtle px-3 py-2 text-body text-text-primary">
              The due time has passed. Your teacher will see that this is late{a.submission && !a.submission.late ? ', even though your first work was on time' : ''}.
            </p>
          )}
          <div className="space-y-2">
            <FilePicker label="Add files" types={limits.file_types} multiple disabled={send.isPending || count >= limits.max_files} onChoose={add} onError={setError} />
            <p className="text-caption text-text-muted">Up to {limits.max_files} files, together at most {fileSize(limits.max_file_size)}.</p>
            {count > 0 && (
              <ul className="divide-y divide-border-subtle rounded-md border border-border-subtle">
                {kept.map((f) => row(`kept-${f.id}`, f.file_name, f.size_bytes, () => setKept(kept.filter((k) => k !== f))))}
                {files.map((f, i) => row(`new-${i}`, f.name, f.size, () => setFiles(files.filter((x) => x !== f))))}
              </ul>
            )}
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="hand-in-text">Text {count > 0 && '(optional)'}</Label>
            <Textarea id="hand-in-text" rows={6} value={text} maxLength={20000} onChange={(e) => setText(e.target.value)} />
          </div>
          <p className="text-caption text-text-muted">You can change your work until your teacher marks it{a.allow_late ? '' : ' or the due time passes'}.</p>
          {error && <p role="alert" className="text-body text-status-error">{error}</p>}
        </form>
        <DialogFooter className="gap-2">
          <Button variant="outline" disabled={send.isPending} onClick={onClose}>Cancel</Button>
          <Button type="submit" form="hand-in-form" disabled={(!text.trim() && count === 0) || send.isPending}>
            {send.isPending ? 'Sending…' : a.submission ? 'Hand in again' : 'Hand in'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default HandInDialog;
