import React from 'react';
import { Label } from '@/components/ui/label';
import { cn } from '@/lib/utils';

/** A labelled control with its problem below. The control needs the same `id` and, for the problem, `aria-describedby`. */
const Field: React.FC<{ id: string; label: string; error?: string; className?: string; children: React.ReactNode }> = ({ id, label, error, className, children }) => (
  <div className={cn('space-y-1.5', className)}>
    <Label htmlFor={id}>{label}</Label>
    {children}
    {error && <p id={`${id}-error`} className="text-caption text-status-error">{error}</p>}
  </div>
);

export default Field;
