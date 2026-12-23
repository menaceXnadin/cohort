import * as React from 'react';
import { Navigate } from 'react-router-dom';
import { useAuth } from '@/contexts/useAuth';
import { FullPageLoader } from '@/components/layout/FullPageLoader';
import { NoPortalNotice } from '@/components/NoPortalNotice';
import { PORTAL_HOME, portalRole } from '@/lib/portalRole';

/**
 * Component that redirects users based on their role
 * Used at routes like "/" to send users to the appropriate dashboard
 */
const RoleRedirect: React.FC = () => {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <FullPageLoader
        title="Authenticating Session"
        caption="Directing you to your institutional portal..."
      />
    );
  }

  if (!user) {
    // Not logged in, redirect to login
    return <Navigate to="/login" replace />;
  }

  const role = portalRole(user.role);
  return role ? <Navigate to={PORTAL_HOME[role]} replace /> : <NoPortalNotice />;
};

export default RoleRedirect;
