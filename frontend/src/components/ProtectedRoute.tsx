import { Navigate, useLocation } from "react-router-dom";
import { useAuth } from "@/contexts/AuthContext";
import { Alert } from "@/components/ui/alert";

export function ProtectedRoute({ children }: { children: React.ReactNode }) {
  const { isAuthenticated, loading, supabaseConfigured } = useAuth();
  const location = useLocation();

  if (loading) {
    return (
      <div className="mx-auto max-w-2xl py-16 text-center text-sm text-muted-foreground" role="status">
        Checking authentication session...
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

  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location.pathname }} replace />;
  }

  return <>{children}</>;
}
