import React from 'react';
import Footer from '@/components/Footer';
import FluentRoot from '@/components/fluent/FluentRoot';
import Navbar from '@/components/Navbar';

/** The website's frame around the application pages. */
const PublicPage: React.FC<{ title: string; intro: React.ReactNode; children: React.ReactNode }> = ({ title, intro, children }) => (
  <FluentRoot>
    <div className="flex min-h-screen flex-col bg-surface-canvas text-text-primary">
      <Navbar />
      <main className="mx-auto w-full max-w-3xl flex-grow space-y-6 px-4 py-10">
        <div className="space-y-1">
          <h1 className="text-title-2 text-text-primary">{title}</h1>
          <div className="text-body text-text-secondary">{intro}</div>
        </div>
        {children}
      </main>
      <Footer />
    </div>
  </FluentRoot>
);

export default PublicPage;
