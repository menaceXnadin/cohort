import React from 'react';
import StudentSidebar from '@/components/StudentSidebar';
import MyLeave from '@/components/leave/MyLeave';

const StudentLeavePage: React.FC = () => (
  <StudentSidebar>
    <MyLeave explanation="Absences on approved leave are excused: they don't lower your attendance." />
  </StudentSidebar>
);

export default StudentLeavePage;
