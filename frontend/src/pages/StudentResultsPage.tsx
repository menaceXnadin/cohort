import React from 'react';
import StudentSidebar from '@/components/StudentSidebar';
import StudentResults from '@/components/results/StudentResults';

const StudentResultsPage: React.FC = () => (
  <StudentSidebar>
    <div className="mx-auto w-full max-w-5xl space-y-4">
      <h1 className="text-page-title text-text-primary">My Results</h1>
      <StudentResults />
    </div>
  </StudentSidebar>
);

export default StudentResultsPage;
