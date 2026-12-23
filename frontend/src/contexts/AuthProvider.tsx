import React, { useState, useEffect } from 'react';
import { AuthContext, AuthContextType } from './AuthContext';
import { api } from '@/integrations/api/client';
import { User } from '@/integrations/api/types';
import { SESSION_ENDED_EVENT, clearAuthToken, getAuthToken, tokenExpiry } from '@/lib/authToken';
import { queryClient } from '@/lib/queryClient';

const REFRESH_BEFORE_MS = 10 * 60 * 1000;

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  // Restore the session on load.
  useEffect(() => {
    const restore = async () => {
      const token = getAuthToken();
      if (token && (tokenExpiry(token) ?? 0) > Date.now()) {
        try {
          setUser(await api.auth.getUser());
        } catch (error) {
          // A rejected token has already been cleared by the api client.
          console.error('Could not restore the session:', error);
        }
      } else if (token) {
        clearAuthToken();
      }
      setLoading(false);
    };
    void restore();
  }, []);

  // Signed out by the server (session ended or revoked), or in another tab.
  useEffect(() => {
    const endLocally = () => {
      queryClient.clear();
      setUser(null);
    };
    const onStorage = (e: StorageEvent) => {
      if ((e.key === 'authToken' || e.key === null) && !getAuthToken()) endLocally();
    };
    window.addEventListener(SESSION_ENDED_EVENT, endLocally);
    window.addEventListener('storage', onStorage);
    return () => {
      window.removeEventListener(SESSION_ENDED_EVENT, endLocally);
      window.removeEventListener('storage', onStorage);
    };
  }, []);

  // The server only refreshes tokens that still work, so renew before the current one runs out.
  useEffect(() => {
    if (!user) return;
    let busy = false;
    const renewIfNeeded = async () => {
      const token = getAuthToken();
      const expiry = token ? tokenExpiry(token) : null;
      if (busy || !expiry || expiry - Date.now() > REFRESH_BEFORE_MS) return;
      busy = true;
      try {
        await api.auth.refreshToken();
      } catch (error) {
        console.warn('Could not renew the session yet:', error); // tried again on the next tick
      } finally {
        busy = false;
      }
    };
    const timer = setInterval(renewIfNeeded, 60_000);
    document.addEventListener('visibilitychange', renewIfNeeded); // timers are throttled in background tabs
    void renewIfNeeded();
    return () => {
      clearInterval(timer);
      document.removeEventListener('visibilitychange', renewIfNeeded);
    };
  }, [user]);

  // Authentication methods using only our backend API
  const signIn = async (email: string, password: string, rememberMe: boolean = true) => {
    try {
      // Authenticate with backend API
      const authResponse = await api.auth.login(email, password);
      
      // Store token based on remember me preference (clear any stale copy first)
      clearAuthToken();
      const storage = rememberMe ? localStorage : sessionStorage;
      storage.setItem('authToken', authResponse.token);
      
      queryClient.clear();
      setUser(authResponse.user);
      return { error: null, user: authResponse.user };
    } catch (error) {
      console.error('Error signing in:', error);
      return { error };
    }
  };

  const signUp = async (email: string, password: string, firstName: string, lastName: string) => {
    // Student registration is handled through admin panel only
    console.warn('Self-registration is disabled. Students must be registered by administrators.');
    return { error: new Error('Self-registration is not available. Please contact your administrator to create an account.') };
  };

  const signOutUser = async () => {
    await api.auth.logout();
    queryClient.clear();
    setUser(null);
  };

  const contextValue: AuthContextType = {
    user,
    loading,
    signIn,
    signUp,
    signOut: signOutUser
  };

  return (
    <AuthContext.Provider value={contextValue}>
      {children}
    </AuthContext.Provider>
  );
}
