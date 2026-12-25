import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import type { Session } from "@supabase/supabase-js";
import { apiLogout, fetchMe, setApiAccessToken } from "@/lib/api";
import { isSupabaseConfigured, supabase } from "@/lib/supabase";
import type { CurrentUserResponse } from "@/types/api";

interface AuthContextValue {
  session: Session | null;
  user: CurrentUserResponse | null;
  loading: boolean;
  isAuthenticated: boolean;
  supabaseConfigured: boolean;
  signUp: (email: string, password: string, fullName: string) => Promise<{ needsEmailConfirm: boolean }>;
  signIn: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  refreshUser: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [user, setUser] = useState<CurrentUserResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(isSupabaseConfigured);

  const syncBackendUser = useCallback(async (activeSession: Session | null) => {
    setApiAccessToken(activeSession?.access_token ?? null);
    if (!activeSession) {
      setUser(null);
      return;
    }
    try {
      const me = await fetchMe();
      setUser(me);
    } catch {
      setUser(null);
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
    setApiAccessToken(null);
    setSession(null);
    setUser(null);
  }, [session]);

  const refreshUser = useCallback(async () => {
    await syncBackendUser(session);
  }, [session, syncBackendUser]);

  return (
    <AuthContext.Provider
      value={{
        session,
        user,
        loading,
        isAuthenticated: Boolean(session && user),
        supabaseConfigured: isSupabaseConfigured,
        signUp,
        signIn,
        signOut,
        refreshUser,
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
