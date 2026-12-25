
import React, { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import * as TabsPrimitive from '@radix-ui/react-tabs';
import { Card } from '@/components/ui/card';
import { buttonVariants } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Tabs, TabsContent } from '@/components/ui/tabs';
import { useAuth } from '@/contexts/useAuth';
import { cn } from '@/lib/utils';
import ChangePasswordForm from '@/components/ChangePasswordForm';
import UniversityForm from '@/components/university/UniversityForm';
import FacePolicySettingsCard from '@/components/face-admin/FacePolicySettingsCard';
import {
  BuildingBank20Regular,
  ChevronRight16Regular,
  LockClosed20Regular,
  Options20Regular,
  People20Regular,
  Person20Regular,
  ScanPerson20Regular,
} from '@fluentui/react-icons';

/* ------------------------------------------------------------------ */
/* Presentational helpers (Teams settings pattern)                     */
/* ------------------------------------------------------------------ */

const SettingsCard: React.FC<{
  title: string;
  description?: string;
  icon?: React.ReactNode;
  children: React.ReactNode;
}> = ({ title, description, icon, children }) => (
  <Card className="border-0 shadow overflow-hidden">
    <div className="flex items-start gap-3 px-5 py-4 border-b border-border-subtle">
      {icon && (
        <div className="h-8 w-8 shrink-0 rounded-md bg-brand-subtle text-brand-foreground grid place-items-center">
          {icon}
        </div>
      )}
      <div className="min-w-0">
        <h2 className="text-subheading text-text-primary">{title}</h2>
        {description && <p className="text-caption text-text-muted mt-0.5">{description}</p>}
      </div>
    </div>
    <div className="divide-y divide-border-subtle">{children}</div>
  </Card>
);

const navTriggerClass =
  'group relative flex h-9 shrink-0 items-center gap-3 rounded-md px-3 text-body text-text-secondary whitespace-nowrap transition-colors duration-150 ease-fluent-standard hover:bg-surface-hover hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring data-[state=active]:bg-surface-selected data-[state=active]:font-semibold data-[state=active]:text-text-primary';

const SettingsPage = () => {
  const { user } = useAuth();
  const [params] = useSearchParams();
  const [activeTab, setActiveTab] = useState(params.get('tab') === 'university' ? 'university' : 'system');

  const categories = [
    { value: 'system', label: 'System', icon: Options20Regular },
    { value: 'university', label: 'University', icon: BuildingBank20Regular },
    { value: 'face', label: 'Face verification', icon: ScanPerson20Regular },
    { value: 'account', label: 'Account', icon: People20Regular },
  ];

  return (
    <div className="w-full">
      <div className="max-w-6xl mx-auto">
        <Tabs
          value={activeTab}
          onValueChange={setActiveTab}
          orientation="vertical"
          className="flex flex-col gap-6 md:flex-row"
        >
          {/* Left: Teams-style settings category list */}
          <aside className="md:w-60 md:shrink-0">
            <div className="mb-3 px-1 md:px-3">
              <h1 className="text-section-title text-text-primary">Settings</h1>
              <p className="text-caption text-text-muted mt-0.5">
                System configuration and your account
              </p>
            </div>
            <TabsPrimitive.List
              aria-label="Settings categories"
              className="flex gap-1 overflow-x-auto pb-1 md:flex-col md:gap-0.5 md:overflow-visible md:pb-0"
            >
              {categories.map(({ value, label, icon: Icon }) => (
                <TabsPrimitive.Trigger key={value} value={value} className={navTriggerClass}>
                  <span
                    aria-hidden
                    className="absolute left-0 top-1/2 h-4 w-[3px] -translate-y-1/2 rounded-full bg-brand opacity-0 transition-opacity duration-150 group-data-[state=active]:opacity-100"
                  />
                  <Icon className="shrink-0 text-text-muted group-data-[state=active]:text-brand-foreground" aria-hidden />
                  {label}
                </TabsPrimitive.Trigger>
              ))}
            </TabsPrimitive.List>
          </aside>

          {/* Right: content panel */}
          <div className="min-w-0 flex-1 space-y-4">
            <TabsContent value="system" className="mt-0 space-y-4 animate-fade-in-up">
              <SettingsCard
                title="System Configuration"
                description="Configure system-wide settings and thresholds"
                icon={<Options20Regular />}
              >
                {/* Attendance Thresholds - Active */}
                <Link
                  to="/app/settings/attendance-thresholds"
                  className="group flex flex-col gap-3 px-5 py-4 transition-colors duration-150 ease-fluent-standard hover:bg-surface-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="flex items-start gap-3 min-w-0">
                    <span className="mt-0.5 shrink-0 text-brand-foreground">
                      <Options20Regular aria-hidden />
                    </span>
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-body-strong text-text-primary">Attendance Thresholds</span>
                        <Badge variant="success" shape="pill">Active</Badge>
                      </div>
                      <p className="text-caption text-text-muted mt-0.5">
                        Configure attendance status thresholds (Excellent, Good, Warning, Critical)
                      </p>
                    </div>
                  </div>
                  <span className={cn(buttonVariants({ variant: 'outline', size: 'sm' }), 'shrink-0')}>
                    Configure
                    <ChevronRight16Regular aria-hidden />
                  </span>
                </Link>

              </SettingsCard>
            </TabsContent>

            <TabsContent value="university" className="mt-0 space-y-4 animate-fade-in-up">
              <UniversityForm />
            </TabsContent>

            <TabsContent value="face" className="mt-0 space-y-4 animate-fade-in-up">
              <FacePolicySettingsCard />
            </TabsContent>

            <TabsContent value="account" className="mt-0 space-y-4 animate-fade-in-up">
              <SettingsCard title="Your account" icon={<Person20Regular />}>
                <dl className="grid grid-cols-1 gap-4 px-5 py-4 sm:grid-cols-2">
                  <div className="min-w-0">
                    <dt className="text-caption text-text-muted">Name</dt>
                    <dd className="break-words text-body text-text-primary">{user?.name || '—'}</dd>
                  </div>
                  <div className="min-w-0">
                    <dt className="text-caption text-text-muted">Email</dt>
                    <dd className="break-words text-body text-text-primary">{user?.email || '—'}</dd>
                  </div>
                </dl>
              </SettingsCard>

              <SettingsCard
                title="Change password"
                description="You stay signed in here. Every other device is signed out."
                icon={<LockClosed20Regular />}
              >
                <ChangePasswordForm />
              </SettingsCard>
            </TabsContent>
          </div>
        </Tabs>
      </div>
    </div>
  );
};

export default SettingsPage;
