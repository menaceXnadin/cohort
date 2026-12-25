import React, { useEffect, useRef, useState } from 'react';
import { CheckmarkCircle20Filled, ImageMultiple20Regular } from '@fluentui/react-icons';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Progress } from '@/components/ui/progress';
import { api, parseApiError } from '@/integrations/api/client';
import { readPhoto } from '@/lib/photo';
import PhotoRules from './PhotoRules';

interface Run {
  total: number;
  done: number;
  added: number;
  finished: boolean;
  problems: Array<{ file: string; message: string }>;
}

/** Add many students' photos: each file is named after the student ID and goes up one at a time. */
const AddPhotosDialog: React.FC<{ onClose: () => void; onAdded: () => void }> = ({ onClose, onAdded }) => {
  const picker = useRef<HTMLInputElement>(null);
  const stopped = useRef(false);
  const [run, setRun] = useState<Run | null>(null);
  const busy = !!run && !run.finished;

  useEffect(() => {
    stopped.current = false;
    return () => {
      stopped.current = true;
    };
  }, []);

  const start = async (files: File[]) => {
    if (files.length === 0) return;
    stopped.current = false;
    const state: Run = { total: files.length, done: 0, added: 0, finished: false, problems: [] };
    setRun({ ...state });
    for (const file of files) {
      if (stopped.current) break;
      try {
        const saved = await api.students.addPhoto(file.name.replace(/\.[^.]+$/, ''), await readPhoto(file));
        state.added += 1;
        if (saved.matches_registered_face === false) {
          state.problems = [...state.problems, { file: file.name, message: 'Added, but it doesn’t look like the face this student registered.' }];
        }
      } catch (err) {
        state.problems = [...state.problems, { file: file.name, message: parseApiError(err).message }];
      }
      state.done += 1;
      setRun({ ...state });
    }
    setRun({ ...state, finished: true });
    if (state.added > 0) onAdded();
  };

  return (
    <Dialog open onOpenChange={(open) => !open && !busy && onClose()}>
      <DialogContent className="max-h-[90dvh] max-w-xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Add photos</DialogTitle>
          <DialogDescription>
            Name each file after the student ID, for example CSC2025001.jpg. A new photo replaces the old one.
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          {!run && <PhotoRules many />}
          <input
            ref={picker}
            type="file"
            accept="image/*"
            multiple
            className="hidden"
            aria-label="Photos of students"
            onChange={(e) => {
              void start(Array.from(e.target.files ?? []));
              e.target.value = '';
            }}
          />
          {run && (
            <div className="space-y-2" role="status">
              {run.finished ? (
                <p className="flex items-start gap-2 text-body text-text-primary">
                  {run.added > 0 && <CheckmarkCircle20Filled className="mt-px shrink-0 text-status-success" aria-hidden />}
                  <strong>
                    {run.added.toLocaleString()} of {run.total.toLocaleString()} {run.total === 1 ? 'photo' : 'photos'} added
                    {run.done < run.total && ' before you stopped'}
                  </strong>
                </p>
              ) : (
                <>
                  <p className="text-body tabular-nums text-text-primary">
                    Checking and saving {Math.min(run.done + 1, run.total).toLocaleString()} of {run.total.toLocaleString()}…
                  </p>
                  <Progress value={(run.done / run.total) * 100} aria-label="Photos done" />
                  <p className="text-caption text-text-muted">Keep this window open until it finishes.</p>
                </>
              )}
            </div>
          )}
          {run && run.problems.length > 0 && (
            <div>
              <h3 className="mb-1.5 text-body-strong text-text-primary">Look at these</h3>
              <ul className="max-h-64 divide-y divide-border-subtle overflow-y-auto rounded-md border border-border-subtle">
                {run.problems.map((p, i) => (
                  <li key={i} className="px-3 py-2">
                    <p className="break-all text-body text-text-primary">{p.file}</p>
                    <p className="text-caption text-text-secondary">{p.message}</p>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>

        <DialogFooter className="gap-2">
          {busy ? (
            <Button variant="outline" onClick={() => { stopped.current = true; }}>
              Stop
            </Button>
          ) : (
            <>
              <Button variant="outline" onClick={onClose}>
                {run ? 'Done' : 'Cancel'}
              </Button>
              <Button onClick={() => picker.current?.click()}>
                <ImageMultiple20Regular aria-hidden />
                {run ? 'Choose more photos' : 'Choose photos'}
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default AddPhotosDialog;
