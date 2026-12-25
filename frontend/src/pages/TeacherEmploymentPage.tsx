import React from 'react';
import TeacherSidebar from '@/components/TeacherSidebar';
import MyEmployment from '@/components/hr/MyEmployment';

const TeacherEmploymentPage: React.FC = () => (
  <TeacherSidebar>
    <MyEmployment path="/teacher/employment" />
  </TeacherSidebar>
);

export default TeacherEmploymentPage;
