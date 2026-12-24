import React from 'react';
import TeacherSidebar from '@/components/TeacherSidebar';
import MaterialClasses from '@/components/materials/MaterialClasses';

const TeacherMaterialsPage: React.FC = () => (
  <TeacherSidebar>
    <div className="mx-auto max-w-7xl">
      <MaterialClasses />
    </div>
  </TeacherSidebar>
);

export default TeacherMaterialsPage;
