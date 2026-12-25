import React from 'react';
import { useSearchParams } from 'react-router-dom';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import AccountView from '@/components/fees/AccountView';
import ClassFees from '@/components/fees/ClassFees';
import PaymentList from '@/components/fees/PaymentList';
import StudentAccounts from '@/components/fees/StudentAccounts';

const TABS = ['students', 'classes', 'payments'];

/** Admin: who owes what, what classes pay, and money received. The open account is in the address (`?student=`). */
const FeesPage: React.FC = () => {
  const [params, setParams] = useSearchParams();
  const studentId = Number(params.get('student'));
  const tab = params.get('tab') ?? '';
  const open = (id: number) => setParams({ student: String(id) });
  if (studentId > 0) return <AccountView key={studentId} studentId={studentId} onBack={() => setParams({})} />;
  return (
    <Tabs value={TABS.includes(tab) ? tab : TABS[0]} onValueChange={(next) => setParams(next === TABS[0] ? {} : { tab: next })}>
      <div className="mb-4 space-y-4">
        <div>
          <h1 className="text-page-title text-text-primary">Fees</h1>
          <p className="text-body text-text-muted">Set fees, charge classes and record what students pay.</p>
        </div>
        <TabsList>
          <TabsTrigger value="students">Students</TabsTrigger>
          <TabsTrigger value="classes">Class fees</TabsTrigger>
          <TabsTrigger value="payments">Payments</TabsTrigger>
        </TabsList>
      </div>
      <TabsContent value="students" className="mt-0"><StudentAccounts onOpen={open} /></TabsContent>
      <TabsContent value="classes" className="mt-0"><ClassFees /></TabsContent>
      <TabsContent value="payments" className="mt-0"><PaymentList onOpen={open} /></TabsContent>
    </Tabs>
  );
};

export default FeesPage;
