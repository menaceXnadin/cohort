import React from 'react';
import TeacherSidebar from '@/components/TeacherSidebar';
import MyLeave from '@/components/leave/MyLeave';

const TeacherLeavePage: React.FC = () => (
  <TeacherSidebar>
    <MyLeave explanation="Ask for leave here. Your classes stay in the timetable until they are cancelled or given to someone else." />
  </TeacherSidebar>
);

export default TeacherLeavePage;
