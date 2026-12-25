import React from 'react';
import { useSearchParams } from 'react-router-dom';
import ClassPicker from '@/components/classes/ClassPicker';
import { api } from '@/integrations/api/client';
import { refToText } from '@/lib/classRef';
import ClassAssignmentsView from './ClassAssignmentsView';
import SubmissionsView from './SubmissionsView';

/** Every class with its assignments, for teachers and admins. `?assignment=` opens one of them. */
const AssignmentClasses: React.FC<{ showFaculties?: boolean }> = ({ showFaculties }) => {
  const [params, setParams] = useSearchParams();
  const opened = Number(params.get('assignment'));
  return (
    <ClassPicker
      title="Assignments"
      description="Set work for a class, see who has handed it in, and mark it."
      counted="assignments"
      countLabel="Assignments"
      load={api.assignments.getClasses}
      showFaculties={showFaculties}
    >
      {(target, onBack) =>
        Number.isInteger(opened) && opened > 0 ? (
          <SubmissionsView assignmentId={opened} onBack={() => setParams({ class: refToText(target) })} />
        ) : (
          <ClassAssignmentsView
            target={target}
            onBack={onBack}
            onOpen={(id) => setParams({ class: refToText(target), assignment: String(id) })}
          />
        )
      }
    </ClassPicker>
  );
};

export default AssignmentClasses;
