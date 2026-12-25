import React from 'react';
import TeacherSidebar from '@/components/TeacherSidebar';
import AssignmentClasses from '@/components/assignments/AssignmentClasses';

const TeacherAssignmentsPage: React.FC = () => (
  <TeacherSidebar>
    <div className="mx-auto max-w-7xl">
      <AssignmentClasses />
    </div>
  </TeacherSidebar>
);

export default TeacherAssignmentsPage;
