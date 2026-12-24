import React from 'react';
import { useSearchParams } from 'react-router-dom';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import GradingRulesCard from '@/components/results/GradingRulesCard';
import RetakesPanel from '@/components/results/RetakesPanel';
import ResultClasses from '@/components/results/ResultClasses';

/** Admin: check and publish the marks teachers submit, and set the grading rules. */
const ResultsPage: React.FC = () => {
  const [params, setParams] = useSearchParams();
  const asked = params.get('tab');
  const tab = asked === 'rules' || asked === 'retakes' ? asked : 'classes';
  const header = (
    <>
      <div>
        <h1 className="text-page-title text-text-primary">Results</h1>
        <p className="text-body text-text-muted">
          Teachers enter and submit marks. Students see their results after you publish them.
        </p>
      </div>
      <TabsList>
        <TabsTrigger value="classes">Classes</TabsTrigger>
        <TabsTrigger value="retakes">Retakes</TabsTrigger>
        <TabsTrigger value="rules">Grading rules</TabsTrigger>
      </TabsList>
    </>
  );
  return (
    <Tabs value={tab} onValueChange={(next) => setParams(next === 'classes' ? {} : { tab: next })}>
      <TabsContent value="classes" className="mt-0">
        <ResultClasses showFaculties header={header} />
      </TabsContent>
      <TabsContent value="retakes" className="mt-0 space-y-4">
        {header}
        <RetakesPanel />
      </TabsContent>
      <TabsContent value="rules" className="mt-0 space-y-4">
        {header}
        <GradingRulesCard />
      </TabsContent>
    </Tabs>
  );
};

export default ResultsPage;
