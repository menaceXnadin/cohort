/**
 * Single place to read/write the JWT. Login stores it in localStorage ("remember me")
 * or sessionStorage (this tab only); every reader must check both.
 */
const KEY = 'authToken';

const safe = <T>(fn: () => T, fallback: T): T => {
  try {
    return fn();
  } catch {
    return fallback; // storage can throw in private mode / restricted contexts
  }
};

export const getAuthToken = (): string | null =>
  safe(() => {
    const raw = localStorage.getItem(KEY) ?? sessionStorage.getItem(KEY);
    return raw ? raw.trim() : null;
  }, null);

/** Replace the token in whichever storage currently holds it (localStorage by default). */
export const setAuthToken = (token: string): void =>
  safe(() => {
    const store = sessionStorage.getItem(KEY) !== null && localStorage.getItem(KEY) === null
      ? sessionStorage
      : localStorage;
    store.setItem(KEY, token);
  }, undefined);

export const clearAuthToken = (): void =>
  safe(() => {
    localStorage.removeItem(KEY);
    sessionStorage.removeItem(KEY);
  }, undefined);

/** When the token stops working (ms since epoch), or null if it can't be read. */
export const tokenExpiry = (token: string): number | null =>
  safe(() => {
    const part = token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
    const { exp } = JSON.parse(atob(part.padEnd(Math.ceil(part.length / 4) * 4, '='))) as { exp?: number };
    return typeof exp === 'number' ? exp * 1000 : null;
  }, null);

/** Fired on `window` when the server rejects the stored token; AuthProvider then signs the user out. */
export const SESSION_ENDED_EVENT = 'auth:session-ended';
