import React from 'react';
import StudentSidebar from '@/components/StudentSidebar';
import MyLibrary from '@/components/library/MyLibrary';

const StudentLibraryPage: React.FC = () => (
  <StudentSidebar>
    <MyLibrary />
  </StudentSidebar>
);

export default StudentLibraryPage;
