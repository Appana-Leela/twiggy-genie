import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import type { Session } from "@supabase/supabase-js";
import { apiLogout, fetchMeWithRetry, isAuthFailureError, setApiAccessToken } from "@/lib/api";
import { isSupabaseConfigured, supabase } from "@/lib/supabase";
import type { CurrentUserResponse } from "@/types/api";

export type BackendServerStatus = "idle" | "waking" | "error";

interface AuthContextValue {
  session: Session | null;
  user: CurrentUserResponse | null;
  loading: boolean;
  serverStatus: BackendServerStatus;
  authError: string | null;
  isAuthenticated: boolean;
  supabaseConfigured: boolean;
  signUp: (email: string, password: string, fullName: string) => Promise<{ needsEmailConfirm: boolean }>;
  signIn: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  refreshUser: () => Promise<void>;
  retryBackendSync: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [user, setUser] = useState<CurrentUserResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(isSupabaseConfigured);
  const [serverStatus, setServerStatus] = useState<BackendServerStatus>("idle");
  const [authError, setAuthError] = useState<string | null>(null);
  const syncSeqRef = useRef(0);

  const syncBackendUser = useCallback(async (activeSession: Session | null) => {
    const seq = ++syncSeqRef.current;
    setApiAccessToken(activeSession?.access_token ?? null);

    if (!activeSession) {
      setUser(null);
      setServerStatus("idle");
      setAuthError(null);
      return;
    }

    setAuthError(null);
    setServerStatus("idle");

    try {
      const me = await fetchMeWithRetry({
        onSlow: () => {
          if (syncSeqRef.current === seq) {
            setServerStatus("waking");
          }
        },
      });
      if (syncSeqRef.current !== seq) return;
      setUser(me);
      setServerStatus("idle");
      setAuthError(null);
    } catch (err) {
      if (syncSeqRef.current !== seq) return;
      if (isAuthFailureError(err)) {
        // Genuine 401/403 authentication rejection: clear backend user & token.
        setApiAccessToken(null);
        setUser(null);
        setServerStatus("idle");
        setAuthError(null);
        return;
      }
      // Transient timeout / network / 5xx error: KEEP the valid Supabase session!
      setServerStatus("error");
      setAuthError(
        "The server took too long to respond or is temporarily unavailable. Your sign-in session is preserved — please retry."
      );
    }
  }, []);

  useEffect(() => {
    if (!supabase) {
      setLoading(false);
      return;
    }
    let mounted = true;
    void supabase.auth.getSession().then(async ({ data }) => {
      if (!mounted) return;
      setSession(data.session);
      await syncBackendUser(data.session);
      if (mounted) setLoading(false);
    });

    const { data: listener } = supabase.auth.onAuthStateChange(async (_event, newSession) => {
      setSession(newSession);
      await syncBackendUser(newSession);
      setLoading(false);
    });

    return () => {
      mounted = false;
      listener.subscription.unsubscribe();
    };
  }, [syncBackendUser]);

  const signUp = useCallback(async (email: string, password: string, fullName: string) => {
    if (!supabase) {
      throw new Error(
        "Supabase Auth is not configured. Set VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY in .env."
      );
    }
    const { data, error } = await supabase.auth.signUp({
      email,
      password,
      options: { data: { full_name: fullName } },
    });
    if (error) throw new Error(error.message);
    return { needsEmailConfirm: !data.session };
  }, []);

  const signIn = useCallback(async (email: string, password: string) => {
    if (!supabase) {
      throw new Error(
        "Supabase Auth is not configured. Set VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY in .env."
      );
    }
    const { error } = await supabase.auth.signInWithPassword({ email, password });
    if (error) throw new Error(error.message);
  }, []);

  const signOut = useCallback(async () => {
    try {
      if (session) await apiLogout();
    } catch {
      // Proceed with local sign-out even if backend logout fails.
    }
    if (supabase) {
      await supabase.auth.signOut();
    }
    syncSeqRef.current += 1;
    setApiAccessToken(null);
    setSession(null);
    setUser(null);
    setServerStatus("idle");
    setAuthError(null);
  }, [session]);

  const refreshUser = useCallback(async () => {
    await syncBackendUser(session);
  }, [session, syncBackendUser]);

  const retryBackendSync = useCallback(async () => {
    if (!session) return;
    setLoading(true);
    await syncBackendUser(session);
    setLoading(false);
  }, [session, syncBackendUser]);

  return (
    <AuthContext.Provider
      value={{
        session,
        user,
        loading,
        serverStatus,
        authError,
        isAuthenticated: Boolean(session && user),
        supabaseConfigured: isSupabaseConfigured,
        signUp,
        signIn,
        signOut,
        refreshUser,
        retryBackendSync,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
