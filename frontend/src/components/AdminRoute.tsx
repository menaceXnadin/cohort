import React from 'react';
import { useAuth } from '@/contexts/useAuth';
import { Navigate } from 'react-router-dom';
import { FullPageLoader } from '@/components/layout/FullPageLoader';
import { PORTAL_HOME, portalRole } from '@/lib/portalRole';

interface AdminRouteProps {
  children: React.ReactNode;
}

const AdminRoute: React.FC<AdminRouteProps> = ({ children }) => {
  const { user, loading } = useAuth();

  if (loading) {
    return <FullPageLoader title="Verifying permissions..." />;
  }

  if (!user) {
    return <Navigate to="/login" replace />;
  }

  if (user.role !== 'admin') {
    // Send everyone else to their own portal
    const role = portalRole(user.role);
    return <Navigate to={role ? PORTAL_HOME[role] : '/dashboard'} replace />;
  }

  return <>{children}</>;
};

export default AdminRoute;
