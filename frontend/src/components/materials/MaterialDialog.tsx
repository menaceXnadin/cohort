import React, { useRef, useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { DocumentArrowUp20Regular } from '@fluentui/react-icons';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { useToast } from '@/hooks/use-toast';
import { api, type ClassMaterials, type CourseMaterial, type ResultClassRef } from '@/integrations/api/client';
import { fileSize } from './files';

interface MaterialDialogProps {
  target: ResultClassRef;
  limits: Pick<ClassMaterials, 'file_types' | 'max_file_size'>;
  kind: 'file' | 'link';
  /** Set to change this one instead of adding. A file itself can't be replaced. */
  material?: CourseMaterial;
  onClose: () => void;
  onSaved: () => void;
}

const MaterialDialog: React.FC<MaterialDialogProps> = ({ target, limits, kind, material, onClose, onSaved }) => {
  const { toast } = useToast();
  const picker = useRef<HTMLInputElement>(null);
  const [title, setTitle] = useState(material?.title ?? '');
  const [description, setDescription] = useState(material?.description ?? '');
  const [url, setUrl] = useState(material?.url ?? '');
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: async () => {
      const texts = { title: title.trim(), description: description.trim(), url: kind === 'link' ? url.trim() : null };
      await (material ? api.materials.change(material.id, texts) : api.materials.add(target, texts, file));
    },
    onSuccess: () => {
      toast({ title: material ? 'Changes saved' : 'Material added' });
      onSaved();
    },
    onError: (e: Error) => setError(e.message),
  });

  const choose = (chosen?: File) => {
    if (!chosen) return;
    setError(null);
    const extension = chosen.name.split('.').pop()?.toLowerCase() ?? '';
    if (!limits.file_types.includes(extension)) {
      setError(`This type of file can't be shared. Allowed: ${limits.file_types.join(', ')}.`);
    } else if (chosen.size > limits.max_file_size) {
      setError(`${chosen.name} is ${fileSize(chosen.size)}. A file can be at most ${fileSize(limits.max_file_size)}.`);
    } else {
      setFile(chosen);
      if (!title.trim()) setTitle(chosen.name.replace(/\.[^.]+$/, '').slice(0, 200));
    }
  };

  const adding = !material;
  const ready = !!title.trim() && (kind === 'link' ? !!url.trim() : !adding || !!file);
  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>{adding ? (kind === 'file' ? 'Add a file' : 'Add a link') : 'Change material'}</DialogTitle>
          <DialogDescription>
            {adding ? 'Every student of this class can open it.' : kind === 'file' ? 'To replace the file, delete this one and add the new file.' : 'Students see the change at once.'}
          </DialogDescription>
        </DialogHeader>
        <form
          id="material-form"
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            setError(null);
            if (ready && !save.isPending) save.mutate();
          }}
        >
          {adding && kind === 'file' && (
            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center gap-3">
                {/* Opens the system's file window; the browser's own file control is never shown */}
                <input
                  ref={picker}
                  type="file"
                  accept={limits.file_types.map((t) => `.${t}`).join(',')}
                  className="hidden"
                  aria-label="File"
                  onChange={(e) => {
                    choose(e.target.files?.[0]);
                    e.target.value = ''; // so the same file can be chosen again
                  }}
                />
                <Button type="button" variant="outline" disabled={save.isPending} onClick={() => picker.current?.click()}>
                  <DocumentArrowUp20Regular aria-hidden /> {file ? 'Choose another file' : 'Choose a file'}
                </Button>
                {file && <span className="min-w-0 break-all text-body text-text-primary">{file.name} · {fileSize(file.size)}</span>}
              </div>
              <p className="text-caption text-text-muted">
                Documents, slides, spreadsheets, pictures, audio, video or zip, up to {fileSize(limits.max_file_size)}.
              </p>
            </div>
          )}
          {kind === 'link' && (
            <div className="space-y-1.5">
              <Label htmlFor="material-url">Web address</Label>
              <Input id="material-url" inputMode="url" value={url} maxLength={2000} placeholder="https://" onChange={(e) => setUrl(e.target.value)} />
            </div>
          )}
          <div className="space-y-1.5">
            <Label htmlFor="material-title">Title</Label>
            <Input id="material-title" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="material-description">Description (optional)</Label>
            <Textarea id="material-description" value={description} maxLength={2000} onChange={(e) => setDescription(e.target.value)} />
          </div>
          {error && <p role="alert" className="text-body text-status-error">{error}</p>}
        </form>
        <DialogFooter>
          <Button variant="outline" disabled={save.isPending} onClick={onClose}>Cancel</Button>
          <Button type="submit" form="material-form" disabled={!ready || save.isPending}>
            {save.isPending ? (file ? 'Uploading…' : 'Saving…') : adding ? 'Add' : 'Save'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default MaterialDialog;
