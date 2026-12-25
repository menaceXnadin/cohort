import React from 'react';
import { useSearchParams } from 'react-router-dom';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import BillList from '@/components/hostel/BillList';
import HostelList from '@/components/hostel/HostelList';
import HostelView from '@/components/hostel/HostelView';
import ResidentList from '@/components/hostel/ResidentList';

const TABS = ['hostels', 'residents', 'fees'];

/** Admin: hostels, who lives in them and their monthly fees. The open hostel is in the address (`?hostel=`). */
const HostelPage: React.FC = () => {
  const [params, setParams] = useSearchParams();
  const hostel = params.get('hostel') ?? '';
  const tab = params.get('tab') ?? '';
  const showResidents = (id: string) => setParams(id ? { tab: 'residents', hostel: id } : { tab: 'residents' });
  if (!tab && Number(hostel) > 0) {
    return <HostelView key={hostel} hostelId={Number(hostel)} onBack={() => setParams({})} onResidents={() => showResidents(hostel)} />;
  }
  return (
    <Tabs value={TABS.includes(tab) ? tab : TABS[0]} onValueChange={(next) => setParams(next === TABS[0] ? {} : { tab: next })}>
      <div className="mb-4 space-y-4">
        <div>
          <h1 className="text-page-title text-text-primary">Hostel</h1>
          <p className="text-body text-text-muted">Rooms, who lives in them and what they pay.</p>
        </div>
        <TabsList>
          <TabsTrigger value="hostels">Hostels</TabsTrigger>
          <TabsTrigger value="residents">Residents</TabsTrigger>
          <TabsTrigger value="fees">Fees</TabsTrigger>
        </TabsList>
      </div>
      <TabsContent value="hostels" className="mt-0"><HostelList onOpen={(id) => setParams({ hostel: String(id) })} /></TabsContent>
      <TabsContent value="residents" className="mt-0"><ResidentList hostelId={hostel} onHostel={showResidents} /></TabsContent>
      <TabsContent value="fees" className="mt-0"><BillList /></TabsContent>
    </Tabs>
  );
};

export default HostelPage;
