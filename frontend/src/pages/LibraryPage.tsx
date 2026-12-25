import React, { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import BookDialog from '@/components/library/BookDialog';
import BookView from '@/components/library/BookView';
import Catalogue from '@/components/library/Catalogue';
import Desk from '@/components/library/Desk';
import LoanList from '@/components/library/LoanList';
import Rules from '@/components/library/Rules';
import { addedCopies } from '@/components/library/format';
import { useToast } from '@/hooks/use-toast';

const TABS = ['desk', 'books', 'loans', 'rules'];

/** Admin: lending desk, catalogue, loans and rules. The open book is in the address (`?book=`). */
const LibraryPage: React.FC = () => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [adding, setAdding] = useState(false);
  const bookId = Number(params.get('book'));
  const tab = params.get('tab') ?? '';
  const open = (id: number) => setParams({ book: String(id) });
  if (bookId > 0) return <BookView key={bookId} bookId={bookId} onBack={() => setParams({ tab: 'books' })} />;
  return (
    <Tabs value={TABS.includes(tab) ? tab : TABS[0]} onValueChange={(next) => setParams(next === TABS[0] ? {} : { tab: next })}>
      <div className="mb-4 space-y-4">
        <div>
          <h1 className="text-page-title text-text-primary">Library</h1>
          <p className="text-body text-text-muted">Lend books, take them back and keep the catalogue.</p>
        </div>
        <TabsList>
          <TabsTrigger value="desk">Desk</TabsTrigger>
          <TabsTrigger value="books">Books</TabsTrigger>
          <TabsTrigger value="loans">Loans</TabsTrigger>
          <TabsTrigger value="rules">Rules</TabsTrigger>
        </TabsList>
      </div>
      <TabsContent value="desk" className="mt-0"><Desk /></TabsContent>
      <TabsContent value="books" className="mt-0"><Catalogue onOpen={open} onAdd={() => setAdding(true)} /></TabsContent>
      <TabsContent value="loans" className="mt-0"><LoanList /></TabsContent>
      <TabsContent value="rules" className="mt-0"><Rules /></TabsContent>
      {adding && (
        <BookDialog
          onClose={() => setAdding(false)}
          onSaved={(id, numbers) => {
            toast({ title: 'Book added', description: addedCopies(numbers) });
            setAdding(false);
            void queryClient.invalidateQueries({ queryKey: ['library'] });
            open(id);
          }}
        />
      )}
    </Tabs>
  );
};

export default LibraryPage;
