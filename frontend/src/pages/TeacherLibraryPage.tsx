import React from 'react';
import TeacherSidebar from '@/components/TeacherSidebar';
import MyLibrary from '@/components/library/MyLibrary';

const TeacherLibraryPage: React.FC = () => (
  <TeacherSidebar>
    <MyLibrary />
  </TeacherSidebar>
);

export default TeacherLibraryPage;
