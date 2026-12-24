import React from 'react';
import { Button } from '@/components/ui/button';

const Pager: React.FC<{ page: number; size: number; total: number; onChange: (page: number) => void }> = ({ page, size, total, onChange }) =>
  total <= size ? null : (
    <div className="flex items-center justify-between gap-3">
      <p className="text-caption text-text-muted">{page * size + 1}–{Math.min((page + 1) * size, total)} of {total}</p>
      <div className="flex gap-2">
        <Button variant="outline" size="sm" disabled={page === 0} onClick={() => onChange(page - 1)}>Previous</Button>
        <Button variant="outline" size="sm" disabled={(page + 1) * size >= total} onClick={() => onChange(page + 1)}>Next</Button>
      </div>
    </div>
  );

export default Pager;
