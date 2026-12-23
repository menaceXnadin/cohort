import React from 'react';
import { Outlet, useLocation } from 'react-router-dom';
import { Eye16Regular, LockClosed24Regular } from '@fluentui/react-icons';
import DashboardSidebar from '@/components/DashboardSidebar';
import { EmptyState } from '@/components/feedback/EmptyState';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { useAuth } from '@/contexts/useAuth';
import { pageAccess } from '@/lib/permissions';

const DashboardLayout = () => {
  const { user } = useAuth();
  const access = pageAccess(user, useLocation().pathname);
  return (
    <DashboardSidebar>
      {access === 'none' ? (
        <EmptyState
          icon={<LockClosed24Regular aria-hidden />}
          title="You don't have access to this page"
          description="Ask someone who manages administrators to give you the permission."
        />
      ) : (
        <>
          {access === 'read' && (
            <Alert className="mb-4" role="status">
              <Eye16Regular aria-hidden />
              <AlertDescription>View only: you don't have permission to make changes on this page.</AlertDescription>
            </Alert>
          )}
          <Outlet />
        </>
      )}
    </DashboardSidebar>
  );
};

export default DashboardLayout;
