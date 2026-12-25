import React from 'react';
import ClassPicker from '@/components/classes/ClassPicker';
import { api } from '@/integrations/api/client';
import ClassMaterialsView from './ClassMaterialsView';

/** Every class with its course materials, for teachers and admins. */
const MaterialClasses: React.FC<{ showFaculties?: boolean }> = ({ showFaculties }) => (
  <ClassPicker
    title="Course materials"
    description="Share slides, notes and links with a class. Only its students can open them."
    counted="materials"
    countLabel="Materials"
    load={api.materials.getClasses}
    showFaculties={showFaculties}
  >
    {(target, onBack) => <ClassMaterialsView target={target} onBack={onBack} />}
  </ClassPicker>
);

export default MaterialClasses;
