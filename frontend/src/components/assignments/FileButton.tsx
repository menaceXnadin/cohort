import React from 'react';
import { useMutation } from '@tanstack/react-query';
import { ArrowDownload16Regular } from '@fluentui/react-icons';
import { Button } from '@/components/ui/button';
import { fileSize, saveFile } from '@/components/materials/files';
import { useToast } from '@/hooks/use-toast';

/** Downloads one file when pressed. */
const FileButton: React.FC<{ name: string; size: number; load: () => Promise<Blob> }> = ({ name, size, load }) => {
  const { toast } = useToast();
  const download = useMutation({
    mutationFn: load,
    onSuccess: (file) => saveFile(file, name),
    onError: (error: Error) => toast({ title: "Couldn't download the file", description: error.message, variant: 'destructive' }),
  });
  return (
    <Button
      type="button" variant="outline" size="sm" className="h-auto min-h-8 max-w-full py-1 text-left" disabled={download.isPending}
      aria-label={`Download ${name}`} onClick={() => download.mutate()}
    >
      <ArrowDownload16Regular className="shrink-0" aria-hidden />
      <span className="min-w-0 whitespace-normal break-all">{name}</span>
      <span className="shrink-0 text-caption text-text-muted">{fileSize(size)}</span>
    </Button>
  );
};

export default FileButton;
