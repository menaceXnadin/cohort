import * as React from 'react';
import { useLocation } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { useAuth } from '@/contexts/useAuth';
import { api } from '@/integrations/api/client';
import { pageAccess } from '@/lib/permissions';
import { AppShell, type NavGroup } from '@/components/layout/AppShell';
import NotificationCenter from '@/components/NotificationCenter';
import {
  Home20Regular,
  Home20Filled,
  People20Regular,
  People20Filled,
  PeopleTeam20Regular,
  PeopleTeam20Filled,
  CalendarLtr20Regular,
  CalendarLtr20Filled,
  ClipboardTaskListLtr20Regular,
  ClipboardTaskListLtr20Filled,
  BuildingMultiple20Regular,
  BuildingMultiple20Filled,
  HatGraduation20Regular,
  Certificate20Regular,
  CalendarCancel20Filled,
  CalendarCancel20Regular,
  DocumentText20Regular,
  BookOpen20Regular,
  Library20Regular,
  BuildingHome20Regular,
  BuildingHome20Filled,
  Library20Filled,
  Briefcase20Regular,
  Briefcase20Filled,
  ContactCard20Regular,
  ContactCard20Filled,
  PersonAdd20Regular,
  PersonAdd20Filled,
  Receipt20Regular,
  Receipt20Filled,
  ClipboardEdit20Regular,
  ClipboardEdit20Filled,
  BookOpen20Filled,
  DocumentText20Filled,
  Certificate20Filled,
  HatGraduation20Filled,
  Clock20Regular,
  Clock20Filled,
  DataTrending20Regular,
  DataTrending20Filled,
  Pulse20Regular,
  Pulse20Filled,
  CalendarSettings20Regular,
  CalendarSettings20Filled,
  Flash20Regular,
  Flash20Filled,
  Alert20Regular,
  Alert20Filled,
  Key20Regular,
  Key20Filled,
  ShieldPerson20Regular,
  ShieldPerson20Filled,
  History20Regular,
  History20Filled,
  Settings20Regular,
  Settings20Filled,
} from '@fluentui/react-icons';

interface DashboardSidebarProps {
  children: React.ReactNode;
}

const DashboardSidebar = ({ children }: DashboardSidebarProps) => {
  const location = useLocation();
  const { signOut, user } = useAuth();

  // Fetch students for count badge
  const { data: students } = useQuery({
    queryKey: ['students', 'summary'],
    queryFn: () => api.students.getSummary(),
    staleTime: 5 * 60 * 1000,
  });

  // Fetch faculties for count badge
  const { data: faculties = [] } = useQuery({
    queryKey: ['faculties'],
    queryFn: () => api.faculties.getAll(),
    staleTime: 5 * 60 * 1000,
  });

  const getPageInfo = () => {
    const path = location.pathname;
    if (path === '/app') return { title: 'Dashboard', description: 'Comprehensive overview and analytics' };
    if (path.includes('/app/students')) return { title: 'Students', description: 'Manage student records and profiles' };
    if (path.includes('/app/admissions')) return { title: 'Admissions', description: 'Applications from new students' };
    if (path.includes('/app/teachers')) return { title: 'Teachers', description: 'Manage teacher accounts and assignments' };
    if (path.includes('/app/calendar')) return { title: 'Academic Calendar', description: 'Manage events, schedules, and academic calendar' };
    if (path.includes('/app/attendance')) return { title: 'Attendance', description: 'Track and analyze attendance data' };
    if (path.includes('/app/faculties')) return { title: 'Faculties', description: 'Manage faculties, semesters, and classes' };
    if (path.includes('/app/promotion')) return { title: 'Promotion', description: 'Move classes to the next semester' };
    if (path.includes('/app/materials')) return { title: 'Course materials', description: 'Files and links shared with classes' };
    if (path.includes('/app/fees')) return { title: 'Fees', description: 'Class fees, student accounts and payments' };
    if (path.includes('/app/library')) return { title: 'Library', description: 'Lending desk, books and loans' };
    if (path.includes('/app/hostel')) return { title: 'Hostel', description: 'Rooms, residents and monthly fees' };
    if (path.includes('/app/staff')) return { title: 'Staff', description: 'Staff records, contracts and salaries' };
    if (path.includes('/app/employment')) return { title: 'My employment', description: 'Your contract, leave and payslips' };
    if (path.includes('/app/leave')) return { title: 'Leave', description: 'Leave requests of students and staff' };
    if (path.includes('/app/exams')) return { title: 'Exams', description: 'Exam timetable, rooms and who may sit' };
    if (path.includes('/app/results')) return { title: 'Results', description: 'Marks, grades and publishing' };
    if (path.includes('/app/schedules')) return { title: 'Schedules', description: 'Class and exam scheduling management' };
    if (path.includes('/app/analytics')) return { title: 'Analytics', description: 'System-wide analytics and reporting' };
    if (path.includes('/app/monitoring')) return { title: 'System Monitor', description: 'Real-time monitoring, alerts, and system status' };
    if (path.includes('/app/auto-absent')) return { title: 'Auto-Absent Control', description: 'Manage automatic absent marking system' };
    if (path.includes('/app/notifications')) return { title: 'Notifications', description: 'System notifications and alerts management' };
    if (path.includes('/app/tools/reset-link')) return { title: 'Password Reset', description: 'Generate secure password reset links for users' };
    if (path.includes('/app/admins')) return { title: 'Administrators', description: 'Who can use the admin pages and what they may change' };
    if (path.includes('/app/change-log')) return { title: 'Change log', description: 'Who changed what, and when' };
    if (path.includes('/app/settings')) return { title: 'Settings', description: 'System configuration and preferences' };
    return { title: 'Dashboard', description: 'Welcome to Cohort' };
  };

  const pageInfo = getPageInfo();

  const allGroups: NavGroup[] = [
    {
      groupLabel: 'Navigation',
      items: [
        { label: 'Dashboard', to: '/app', icon: Home20Regular, activeIcon: Home20Filled, end: true },
        { label: 'Students', to: '/app/students', icon: People20Regular, activeIcon: People20Filled, badge: students?.total ? students.total.toLocaleString() : undefined },
        { label: 'Admissions', to: '/app/admissions', icon: PersonAdd20Regular, activeIcon: PersonAdd20Filled },
        { label: 'Teachers', to: '/app/teachers', icon: PeopleTeam20Regular, activeIcon: PeopleTeam20Filled, isNew: true },
        { label: 'Academic Calendar', to: '/app/calendar', icon: CalendarLtr20Regular, activeIcon: CalendarLtr20Filled, isNew: true },
        { label: 'Attendance', to: '/app/attendance', icon: ClipboardTaskListLtr20Regular, activeIcon: ClipboardTaskListLtr20Filled },
        { label: 'Leave', to: '/app/leave', icon: CalendarCancel20Regular, activeIcon: CalendarCancel20Filled },
        { label: 'Faculties', to: '/app/faculties', icon: BuildingMultiple20Regular, activeIcon: BuildingMultiple20Filled, badge: faculties.length > 0 ? faculties.length.toString() : undefined },
        { label: 'Promotion', to: '/app/promotion', icon: HatGraduation20Regular, activeIcon: HatGraduation20Filled },
        { label: 'Materials', to: '/app/materials', icon: BookOpen20Regular, activeIcon: BookOpen20Filled },
        { label: 'Assignments', to: '/app/assignments', icon: ClipboardEdit20Regular, activeIcon: ClipboardEdit20Filled },
        { label: 'Exams', to: '/app/exams', icon: DocumentText20Regular, activeIcon: DocumentText20Filled },
        { label: 'Results', to: '/app/results', icon: Certificate20Regular, activeIcon: Certificate20Filled },
        { label: 'Fees', to: '/app/fees', icon: Receipt20Regular, activeIcon: Receipt20Filled },
        { label: 'Library', to: '/app/library', icon: Library20Regular, activeIcon: Library20Filled },
        { label: 'Hostel', to: '/app/hostel', icon: BuildingHome20Regular, activeIcon: BuildingHome20Filled },
        { label: 'Staff', to: '/app/staff', icon: Briefcase20Regular, activeIcon: Briefcase20Filled },
        { label: 'Schedules', to: '/app/schedules', icon: Clock20Regular, activeIcon: Clock20Filled },
      ]
    },
    {
      groupLabel: 'Analytics',
      items: [
        { label: 'Analytics', to: '/app/analytics', icon: DataTrending20Regular, activeIcon: DataTrending20Filled, isNew: true },
        { label: 'System Monitor', to: '/app/monitoring', icon: Pulse20Regular, activeIcon: Pulse20Filled, isNew: true },
      ]
    },
    {
      groupLabel: 'System',
      items: [
        { label: 'Semester Setup', to: '/app/admin/semester-configuration', icon: CalendarSettings20Regular, activeIcon: CalendarSettings20Filled, isNew: true },
        { label: 'Auto-Absent Control', to: '/app/auto-absent', icon: Flash20Regular, activeIcon: Flash20Filled, isNew: true },
        { label: 'Notifications', to: '/app/notifications', icon: Alert20Regular, activeIcon: Alert20Filled, isNew: true },
        { label: 'Password Reset', to: '/app/tools/reset-link', icon: Key20Regular, activeIcon: Key20Filled, isNew: true },
        { label: 'Administrators', to: '/app/admins', icon: ShieldPerson20Regular, activeIcon: ShieldPerson20Filled },
        { label: 'Change log', to: '/app/change-log', icon: History20Regular, activeIcon: History20Filled },
        { label: 'Settings', to: '/app/settings', icon: Settings20Regular, activeIcon: Settings20Filled },
        { label: 'My employment', to: '/app/employment', icon: ContactCard20Regular, activeIcon: ContactCard20Filled },
      ]
    }
  ];
  const navGroups = allGroups.map((group) => ({
    ...group,
    items: group.items.filter((item) => pageAccess(user, item.to) !== 'none'),
  }));

  return (
    <AppShell
      roleLabel="Administrator"
      navGroups={navGroups}
      user={user}
      onSignOut={signOut}
      pageTitle={pageInfo.title}
      pageDescription={pageInfo.description}
      headerActions={<NotificationCenter />}
    >
      {children}
    </AppShell>
  );
};

export default DashboardSidebar;
