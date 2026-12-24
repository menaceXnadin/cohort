import React from 'react';
import TeacherSidebar from '@/components/TeacherSidebar';
import ResultClasses from '@/components/results/ResultClasses';

const TeacherResultsPage: React.FC = () => (
  <TeacherSidebar>
    <div className="mx-auto max-w-7xl">
      <ResultClasses
        header={
          <div>
            <h1 className="text-page-title text-text-primary">Marks</h1>
            <p className="text-body text-text-muted">
              Enter the marks of your classes and submit them. Students see them once the administration publishes them.
            </p>
          </div>
        }
      />
    </div>
  </TeacherSidebar>
);

export default TeacherResultsPage;
