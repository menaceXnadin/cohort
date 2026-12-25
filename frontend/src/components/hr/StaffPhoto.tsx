import React, { useRef } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { PhotoFrame } from '@/components/students/StudentPhoto';
import { useToast } from '@/hooks/use-toast';
import { api, type StaffRecord } from '@/integrations/api/client';
import { asDataUrl, readPhoto } from '@/lib/photo';

/** The photo for somebody's ID card, with a button to add or replace it. */
const StaffPhoto: React.FC<{ staff: StaffRecord }> = ({ staff }) => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const picker = useRef<HTMLInputElement>(null);
  const { data } = useQuery({
    queryKey: ['staff-photo', staff.id, staff.photo_at],
    queryFn: async () => asDataUrl(await api.hr.getPhoto(staff.id)),
    enabled: !!staff.photo_at,
    staleTime: Infinity,
  });
  const save = useMutation({
    mutationFn: async (file: File) => api.hr.setPhoto(staff.id, await readPhoto(file)),
    onSuccess: () => {
      toast({ title: 'Photo saved' });
      void queryClient.invalidateQueries({ queryKey: ['hr', 'staff', staff.id] });
      void queryClient.invalidateQueries({ queryKey: ['id-cards'] });
    },
    onError: (error: Error) => toast({ title: 'Photo not saved', description: error.message, variant: 'destructive' }),
  });
  return (
    <div className="w-28 shrink-0 space-y-2">
      <PhotoFrame src={data} alt={`Photo of ${staff.name}`} />
      <input
        ref={picker} type="file" accept="image/*" className="hidden" aria-label={`Photo of ${staff.name}`}
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) save.mutate(file);
          e.target.value = '';
        }}
      />
      <Button size="sm" variant="outline" className="w-full" disabled={save.isPending} onClick={() => picker.current?.click()}>
        {save.isPending ? 'Saving…' : staff.photo_at ? 'Change photo' : 'Add photo'}
      </Button>
    </div>
  );
};

export default StaffPhoto;
