import { Navigate, useLocation } from "react-router-dom";
import { Loader2, RefreshCw } from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";

export function ProtectedRoute({ children }: { children: React.ReactNode }) {
  const {
    session,
    user,
    isAuthenticated,
    loading,
    serverStatus,
    authError,
    supabaseConfigured,
    retryBackendSync,
  } = useAuth();
  const location = useLocation();

  if (loading) {
    return (
      <div
        className="mx-auto flex max-w-2xl flex-col items-center gap-3 py-16 text-center text-sm text-muted-foreground"
        role="status"
        aria-live="polite"
      >
        <Loader2 className="h-5 w-5 animate-spin text-primary" aria-hidden="true" />
        <p>
          {serverStatus === "waking"
            ? "Waking up server… This can take up to 60 seconds after inactivity."
            : "Checking authentication session..."}
        </p>
      </div>
    );
  }

  if (!supabaseConfigured) {
    return (
      <div className="mx-auto max-w-xl py-12">
        <Alert variant="warning">
          <p className="font-semibold">Authentication Not Configured</p>
          <p className="mt-1">
            Set <code>VITE_SUPABASE_URL</code> and <code>VITE_SUPABASE_ANON_KEY</code> in your
            local <code>.env</code> file to sign in and access protected pages.
          </p>
        </Alert>
      </div>
    );
  }

  // Transient server error/timeout while Supabase session is still valid: DO NOT bounce to /login.
  if (session && !user && serverStatus === "error") {
    return (
      <div className="mx-auto max-w-xl space-y-4 py-12">
        <Alert variant="warning">
          <p className="font-semibold">Server Unavailable (Session Preserved)</p>
          <p className="mt-1">
            {authError ||
              "We could not reach the Twiggy Genie backend yet. It may still be waking up."}
          </p>
        </Alert>
        <Button type="button" onClick={() => void retryBackendSync()}>
          <RefreshCw className="mr-2 h-4 w-4" aria-hidden="true" />
          Retry connection
        </Button>
      </div>
    );
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location.pathname }} replace />;
  }

  return <>{children}</>;
}
