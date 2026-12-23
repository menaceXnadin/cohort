import React, { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Note20Regular, Save16Regular } from '@fluentui/react-icons';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { useStudentNotes } from '@/hooks/useStudentNotes';
import { useToast } from '@/hooks/use-toast';
import { api } from '@/integrations/api/client';

const MAX_LENGTH = 5000; // same as the server

/** Give it `key={studentId}` so an unsaved draft never carries over to another student. */
const StudentNotes: React.FC<{ studentId: string }> = ({ studentId }) => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState('');
  const { data: notes = [], isLoading, isError, refetch } = useStudentNotes(studentId);

  const save = useMutation({
    mutationFn: (note: string) => api.students.addNote(studentId, note),
    onSuccess: () => {
      setDraft('');
      toast({ title: 'Note saved' });
      void queryClient.invalidateQueries({ queryKey: ['student-notes', studentId] });
    },
    onError: (error) => {
      toast({ title: "Couldn't save the note", description: error.message, variant: 'destructive' });
    },
  });

  return (
    <section className="rounded-lg bg-surface-default shadow">
      <header className="flex items-center gap-2 border-b border-border-subtle px-5 py-4">
        <Note20Regular className="text-brand-foreground" aria-hidden />
        <h3 className="text-subheading text-text-primary">Teacher Notes & Decision Log</h3>
      </header>
      <div className="space-y-4 p-5">
        <div className="flex flex-col gap-1">
          <label htmlFor="isa-teacher-notes" className="text-body-strong text-text-primary">Add a note</label>
          <Textarea
            id="isa-teacher-notes"
            aria-describedby="isa-teacher-notes-hint"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="Observations, decisions made, follow-up…"
            rows={4}
            maxLength={MAX_LENGTH}
            disabled={save.isPending}
          />
          <p id="isa-teacher-notes-hint" className="text-caption text-text-muted">
            Admins and this student's teachers can read notes; the student can't. Saved notes can't be edited or deleted.
          </p>
        </div>
        <div className="flex justify-end">
          <Button onClick={() => save.mutate(draft)} disabled={!draft.trim() || save.isPending}>
            <Save16Regular aria-hidden />
            {save.isPending ? 'Saving…' : 'Save note'}
          </Button>
        </div>

        {isLoading ? (
          <p className="text-body text-text-muted">Loading notes…</p>
        ) : isError ? (
          <div role="alert" className="flex flex-wrap items-center gap-3 text-body text-status-error">
            Couldn't load the saved notes.
            <Button variant="outline" size="sm" onClick={() => void refetch()}>Try again</Button>
          </div>
        ) : notes.length === 0 ? (
          <p className="text-body text-text-muted">No notes yet.</p>
        ) : (
          <ul className="divide-y divide-border-subtle border-t border-border-subtle">
            {notes.map((n) => (
              <li key={n.id} className="py-3">
                <p className="whitespace-pre-wrap break-words text-body text-text-primary">{n.note}</p>
                <p className="mt-1 text-caption text-text-muted">
                  {n.author_name} · {new Date(n.created_at).toLocaleString()}
                </p>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
};

export default StudentNotes;
