import { QueryClient } from '@tanstack/react-query';

/** Shared so AuthProvider can empty it: one user's cached data must never reach the next. */
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: (failureCount, error) => {
        // Don't retry on authentication errors
        if (error.message.includes('authenticated') || error.message.includes('401')) {
          return false;
        }
        return failureCount < 2;
      },
      staleTime: 5 * 60 * 1000, // 5 minutes
      refetchOnWindowFocus: false, // Disable auto-refetch when switching tabs
      refetchOnReconnect: false, // Disable auto-refetch on internet reconnect
    },
  },
});
