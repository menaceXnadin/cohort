import * as React from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { useAuth } from '@/contexts/useAuth';
import { api } from '@/integrations/api/client';
import { AppShell, type NavGroup } from '@/components/layout/AppShell';
import {
  Home20Regular,
  Home20Filled,
  ClipboardTaskListLtr20Regular,
  ClipboardTaskListLtr20Filled,
  CalendarLtr20Regular,
  CalendarLtr20Filled,
  Certificate20Regular,
  CalendarCancel20Filled,
  CalendarCancel20Regular,
  DocumentText20Regular,
  BookOpen20Regular,
  Library20Regular,
  BuildingHome20Regular,
  BuildingHome20Filled,
  Library20Filled,
  Receipt20Regular,
  Receipt20Filled,
  ClipboardEdit20Regular,
  ClipboardEdit20Filled,
  BookOpen20Filled,
  DocumentText20Filled,
  Certificate20Filled,
  Alert20Regular,
  Alert20Filled,
  PersonCircle20Regular,
  PersonCircle20Filled,
  Camera20Regular,
  Camera20Filled,
  ScanPerson20Regular,
  ScanPerson20Filled,
} from '@fluentui/react-icons';

interface StudentSidebarProps {
  children: React.ReactNode;
}

const StudentSidebar = ({ children }: StudentSidebarProps) => {
  const location = useLocation();
  const navigate = useNavigate();
  const { signOut, user } = useAuth();

  // Check face registration status
  const { data: studentData } = useQuery({
    queryKey: ['current-student-sidebar', user?.email],
    queryFn: async () => {
      if (!user?.email) return null;
      try {
        return await api.students.getMe();
      } catch (error) {
        return null;
      }
    },
    enabled: !!user?.email,
  });

  // `face_encoding` is always null in payloads; use `face_registered`.
  const isFaceRegistered = !!studentData?.face_registered;

  const getPageInfo = () => {
    const path = location.pathname;
    if (path === '/student' || path === '/student/dashboard') return { title: 'Student Dashboard', description: 'Overview of your academic attendance' };
    if (path.startsWith('/student/attendance/mark')) return { title: 'Check in', description: 'Face check-in for your current class' };
    if (path.includes('/student/attendance')) return { title: 'My Attendance', description: 'Attendance records and session history' };
    if (path.includes('/student/materials')) return { title: 'Course materials', description: 'Files and links from your teachers' };
    if (path.includes('/student/assignments')) return { title: 'Assignments', description: 'Work to hand in, and your marks' };
    if (path.includes('/student/fees')) return { title: 'My Fees', description: 'What you owe, and your payments' };
    if (path.includes('/student/library')) return { title: 'Library', description: 'Your books and the catalogue' };
    if (path.includes('/student/hostel')) return { title: 'Hostel', description: 'Your room in a hostel' };
    if (path.includes('/student/leave')) return { title: 'Leave', description: 'Your leave requests' };
    if (path.includes('/student/exams')) return { title: 'My Exams', description: 'Exam dates, rooms and seats' };
    if (path.includes('/student/results')) return { title: 'My Results', description: 'Marks, grades and GPA' };
    if (path.includes('/student/calendar')) return { title: 'Academic Calendar', description: 'Institutional dates, exams, and holidays' };
    if (path.includes('/student/notifications')) return { title: 'Notifications', description: 'Student announcements and alerts' };
    if (path.includes('/student/profile')) return { title: 'My Profile', description: 'Student record and personal details' };
    if (path.includes('/student/face-registration') || path === '/face-registration') return { title: 'Face Registration', description: 'Biometric registration for automated check-in' };
    return { title: 'Student Portal', description: 'Welcome to Cohort Student Portal' };
  };

  const pageInfo = getPageInfo();

  const navGroups: NavGroup[] = [
    {
      groupLabel: 'Student Portal',
      items: [
        { label: 'Dashboard', to: '/student', icon: Home20Regular, activeIcon: Home20Filled, end: true },
        { label: 'Check in', to: '/student/attendance/mark', icon: ScanPerson20Regular, activeIcon: ScanPerson20Filled },
        { label: 'My Attendance', to: '/student/attendance', icon: ClipboardTaskListLtr20Regular, activeIcon: ClipboardTaskListLtr20Filled, end: true },
        { label: 'Materials', to: '/student/materials', icon: BookOpen20Regular, activeIcon: BookOpen20Filled },
        { label: 'Assignments', to: '/student/assignments', icon: ClipboardEdit20Regular, activeIcon: ClipboardEdit20Filled },
        { label: 'Leave', to: '/student/leave', icon: CalendarCancel20Regular, activeIcon: CalendarCancel20Filled },
        { label: 'My Exams', to: '/student/exams', icon: DocumentText20Regular, activeIcon: DocumentText20Filled },
        { label: 'My Results', to: '/student/results', icon: Certificate20Regular, activeIcon: Certificate20Filled },
        { label: 'My Fees', to: '/student/fees', icon: Receipt20Regular, activeIcon: Receipt20Filled },
        { label: 'Library', to: '/student/library', icon: Library20Regular, activeIcon: Library20Filled },
        { label: 'Hostel', to: '/student/hostel', icon: BuildingHome20Regular, activeIcon: BuildingHome20Filled },
        { label: 'Academic Calendar', to: '/student/calendar', icon: CalendarLtr20Regular, activeIcon: CalendarLtr20Filled },
        { label: 'Notifications', to: '/student/notifications', icon: Alert20Regular, activeIcon: Alert20Filled },
        { label: 'My Profile', to: '/student/profile', icon: PersonCircle20Regular, activeIcon: PersonCircle20Filled },
        {
          label: 'Face Registration',
          to: '/face-registration',
          icon: Camera20Regular,
          activeIcon: Camera20Filled,
          badge: isFaceRegistered ? 'Ready' : undefined
        },
      ]
    }
  ];

  return (
    <AppShell
      roleLabel="Student"
      navGroups={navGroups}
      user={user}
      onSignOut={signOut}
      pageTitle={pageInfo.title}
      pageDescription={pageInfo.description}
      onViewProfile={() => navigate('/student/profile')}
    >
      {children}
    </AppShell>
  );
};

export default StudentSidebar;
