import { useEffect, useState } from 'react';

/** `value` once it has stopped changing for a moment, e.g. to search on the server while typing. */
export const useDebounced = <T>(value: T, delay = 300): T => {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(value), delay);
    return () => window.clearTimeout(timer);
  }, [value, delay]);
  return settled;
};
