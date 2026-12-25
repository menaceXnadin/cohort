import React, { useContext, useEffect } from 'react';
import { FluentProvider, teamsDarkTheme, teamsLightTheme, useThemeClassName } from '@fluentui/react-components';
import { ThemeProviderContext } from '@/components/ThemeProvider';
import ConfirmDialogHost from './ConfirmDialogHost';
import TitleTooltips from './TitleTooltips';

const PORTAL = '[data-portal-node]';
const EVENTS = ['focusin', 'pointerdown', 'wheel', 'touchmove'] as const;

/**
 * Our Radix dialogs treat everything outside them as "outside": they pull focus back, close on a
 * click and block scrolling. Fluent popups open in `<body>`, so keep their events from reaching
 * Radix's listeners on `document` (React's own listeners sit below `<body>` and still run).
 */
const keepFromDialogs = (event: Event) => {
  if (event.target instanceof Element && event.target.closest(PORTAL)) event.stopPropagation();
};
/** The same for focus that leaves a Radix dialog for a Fluent popup, such as a `confirmDialog()` question. */
const keepFocusMove = (event: FocusEvent) => {
  if (event.relatedTarget instanceof Element && event.relatedTarget.closest(PORTAL)) event.stopPropagation();
};

/** Radix dialogs also open in `<body>`, so the theme's CSS variables must be there too. */
const ThemeOnBody: React.FC = () => {
  const names = useThemeClassName();
  useEffect(() => {
    const classes = names.split(' ').filter(Boolean);
    document.body.classList.add(...classes);
    return () => document.body.classList.remove(...classes);
  }, [names]);
  return null;
};

/** Fluent UI theme for the portals (Teams light/dark), plus the host for `confirmDialog()`. */
const FluentRoot: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { resolvedTheme } = useContext(ThemeProviderContext);

  useEffect(() => {
    EVENTS.forEach((name) => document.body.addEventListener(name, keepFromDialogs));
    document.body.addEventListener('focusout', keepFocusMove);
    return () => {
      EVENTS.forEach((name) => document.body.removeEventListener(name, keepFromDialogs));
      document.body.removeEventListener('focusout', keepFocusMove);
    };
  }, []);

  return (
    <FluentProvider theme={resolvedTheme === 'dark' ? teamsDarkTheme : teamsLightTheme} style={{ display: 'contents' }}>
      {children}
      <ThemeOnBody />
      <ConfirmDialogHost />
      <TitleTooltips />
    </FluentProvider>
  );
};

export default FluentRoot;
