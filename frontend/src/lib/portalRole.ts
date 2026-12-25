export type PortalRole = 'admin' | 'teacher' | 'student' | 'guardian';

/** Normalise the backend role (`faculty` is the teacher role). Null = no portal for this role. */
export const portalRole = (role: string | undefined): PortalRole | null => {
  if (role === 'admin' || role === 'student' || role === 'guardian') return role;
  if (role === 'teacher' || role === 'faculty') return 'teacher';
  return null;
};

export const PORTAL_HOME: Record<PortalRole, string> = {
  admin: '/app',
  teacher: '/teacher',
  student: '/student',
  guardian: '/guardian',
};
