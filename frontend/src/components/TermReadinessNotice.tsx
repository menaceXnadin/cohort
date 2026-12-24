/** Admin reminder: the next term, or a term's timetable, still has to be set up. */
import React from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Warning16Regular } from '@fluentui/react-icons';
import { Button } from '@/components/ui/button';
import { MessageBar, formatDateLabel } from '@/components/attendance-admin/shared';
import { useAuth } from '@/contexts/useAuth';
import { api, type TermReadinessItem } from '@/integrations/api/client';
import { hasPermission } from '@/lib/permissions';

const date = (value: string) => formatDateLabel(value, { month: 'short', day: 'numeric', year: 'numeric' });
const inDays = (days: number) => (days === 0 ? 'today' : days === 1 ? 'tomorrow' : `in ${days} days`);

const describe = ({ issue, term, days }: TermReadinessItem): { title: string; text: string } => {
  if (!term || days === null) {
    return { title: 'No term has been set up.', text: 'There are no classes or check-ins until you add one.' };
  }
  if (issue === 'no_timetable') {
    return days > 0
      ? {
          title: `${term.name} has no timetable.`,
          text: `It starts ${inDays(days)} (${date(term.start_date)}) and will have no classes or check-ins until you add or copy one.`,
        }
      : { title: `${term.name} has no timetable.`, text: 'It has started, but there are no classes or check-ins until you add or copy one.' };
  }
  return days >= 0
    ? {
        title: `${term.name} ends ${inDays(days)} and no term follows it.`,
        text: `After ${date(term.end_date)} there are no classes or check-ins until you add the next term.`,
      }
    : {
        title: `${term.name} ended on ${date(term.end_date)} and no term follows it.`,
        text: 'There are no classes or check-ins until you add the next term.',
      };
};

const TermReadinessNotice: React.FC = () => {
  const { user } = useAuth();
  const { data: items = [] } = useQuery({
    queryKey: ['semester-config', 'readiness'],
    queryFn: () => api.semesterConfig.readiness(),
    enabled: hasPermission(user, 'manage_academics'), // only they can fix it
  });
  if (items.length === 0) return null;

  return (
    <div className="space-y-2">
      {items.map((item) => {
        const { title, text } = describe(item);
        return (
          <MessageBar key={`${item.issue}-${item.term?.id}`} tone="warning" icon={<Warning16Regular />}>
            <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
              <p>
                <strong className="font-semibold">{title}</strong> {text}
              </p>
              <Button asChild variant="outline" size="sm" className="shrink-0 self-start sm:self-center">
                {item.issue === 'no_timetable' ? (
                  <Link to={`/app/schedules?term=${item.term?.id}`}>Open timetable</Link>
                ) : (
                  <Link to="/app/admin/semester-configuration">Add a term</Link>
                )}
              </Button>
            </div>
          </MessageBar>
        );
      })}
    </div>
  );
};

export default TermReadinessNotice;
