import React, { useRef } from 'react';
import { DocumentArrowUp20Regular } from '@fluentui/react-icons';
import { Button } from '@/components/ui/button';

interface FilePickerProps {
  label: string;
  /** Extensions without the dot. */
  types: string[];
  multiple?: boolean;
  disabled?: boolean;
  onChoose: (files: File[]) => void;
  /** Why a chosen file can't be used. */
  onError: (message: string) => void;
}

/** A button that opens the system's file window; the browser's own file control is never shown. */
const FilePicker: React.FC<FilePickerProps> = ({ label, types, multiple, disabled, onChoose, onError }) => {
  const picker = useRef<HTMLInputElement>(null);
  const choose = (files: File[]) => {
    const wrong = files.find((f) => !types.includes(f.name.split('.').pop()?.toLowerCase() ?? ''));
    if (wrong) onError(`${wrong.name}: this type of file can't be used. Allowed: ${types.join(', ')}.`);
    else if (files.length > 0) onChoose(files);
  };
  return (
    <>
      <input
        ref={picker}
        type="file"
        multiple={multiple}
        accept={types.map((t) => `.${t}`).join(',')}
        className="hidden"
        aria-label={label}
        onChange={(e) => {
          choose(Array.from(e.target.files ?? []));
          e.target.value = ''; // so the same file can be chosen again
        }}
      />
      <Button type="button" variant="outline" disabled={disabled} onClick={() => picker.current?.click()}>
        <DocumentArrowUp20Regular aria-hidden /> {label}
      </Button>
    </>
  );
};

export default FilePicker;
