import React from 'react';
import { useSearchParams } from 'react-router-dom';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import Allowance from '@/components/hr/Allowance';
import SalaryMonths from '@/components/hr/SalaryMonths';
import SalaryView from '@/components/hr/SalaryView';
import StaffList from '@/components/hr/StaffList';
import StaffView from '@/components/hr/StaffView';

const TABS = ['staff', 'salaries', 'leave'];

/** Admin: who works here, and their salaries. The open person or month is in the address (`?staff=`, `?month=`). */
const StaffPage: React.FC = () => {
  const [params, setParams] = useSearchParams();
  const staff = Number(params.get('staff'));
  const month = Number(params.get('month'));
  const tab = params.get('tab') ?? '';
  if (staff > 0) return <StaffView key={staff} staffId={staff} onBack={() => setParams({})} />;
  if (month > 0) return <SalaryView key={month} monthId={month} onBack={() => setParams({ tab: 'salaries' })} />;
  return (
    <Tabs value={TABS.includes(tab) ? tab : TABS[0]} onValueChange={(next) => setParams(next === TABS[0] ? {} : { tab: next })}>
      <div className="mb-4 space-y-4">
        <div>
          <h1 className="text-page-title text-text-primary">Staff</h1>
          <p className="text-body text-text-muted">Who works here, their contracts and salaries.</p>
        </div>
        <TabsList>
          <TabsTrigger value="staff">Staff</TabsTrigger>
          <TabsTrigger value="salaries">Salaries</TabsTrigger>
          <TabsTrigger value="leave">Paid leave</TabsTrigger>
        </TabsList>
      </div>
      <TabsContent value="staff" className="mt-0"><StaffList onOpen={(id) => setParams({ staff: String(id) })} /></TabsContent>
      <TabsContent value="salaries" className="mt-0"><SalaryMonths onOpen={(id) => setParams({ month: String(id) })} /></TabsContent>
      <TabsContent value="leave" className="mt-0"><Allowance /></TabsContent>
    </Tabs>
  );
};

export default StaffPage;
