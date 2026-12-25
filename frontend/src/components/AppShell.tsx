import { useState } from "react";
import { Link, NavLink, Outlet, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  LayoutDashboard,
  LogOut,
  Menu,
  ShoppingCart,
  Sparkles,
  Store,
  User,
  X,
  ClipboardList,
} from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";
import { fetchCart } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

export function AppShell() {
  const { isAuthenticated, user, signOut } = useAuth();
  const navigate = useNavigate();
  const [mobileOpen, setMobileOpen] = useState(false);

  const cartQuery = useQuery({
    queryKey: ["cart"],
    queryFn: fetchCart,
    enabled: isAuthenticated,
  });

  const itemCount =
    cartQuery.data?.items.reduce((sum, item) => sum + item.quantity, 0) ?? 0;

  const handleSignOut = async () => {
    await signOut();
    navigate("/");
  };

  const navLinkClass = ({ isActive }: { isActive: boolean }) =>
    cn(
      "inline-flex min-h-[40px] items-center gap-1.5 rounded-md px-3 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
      isActive ? "bg-accent text-accent-foreground" : "text-foreground/80 hover:bg-muted"
    );

  return (
    <div className="flex min-h-screen flex-col bg-background">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-md focus:bg-primary focus:px-4 focus:py-2 focus:text-primary-foreground"
      >
        Skip to main content
      </a>

      <header className="sticky top-0 z-40 border-b bg-background/95 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-4 px-4 sm:px-6">
          <Link to="/" className="flex items-center gap-2 font-bold text-xl tracking-tight">
            <span className="inline-flex h-9 w-9 items-center justify-center rounded-lg bg-primary text-primary-foreground">
              <Sparkles className="h-5 w-5" aria-hidden="true" />
            </span>
            <span>Twiggy Genie</span>
          </Link>

          <nav aria-label="Primary navigation" className="hidden items-center gap-1 md:flex">
            <NavLink to="/restaurants" className={navLinkClass}>
              <Store className="h-4 w-4" aria-hidden="true" />
              Restaurants
            </NavLink>
            {isAuthenticated && (
              <>
                <NavLink to="/dashboard" className={navLinkClass}>
                  <LayoutDashboard className="h-4 w-4" aria-hidden="true" />
                  Dashboard
                </NavLink>
                <NavLink to="/genie" className={navLinkClass}>
                  <Sparkles className="h-4 w-4" aria-hidden="true" />
                  Genie AI
                </NavLink>
                <NavLink to="/orders" className={navLinkClass}>
                  <ClipboardList className="h-4 w-4" aria-hidden="true" />
                  Orders
                </NavLink>
                <NavLink to="/profile" className={navLinkClass}>
                  <User className="h-4 w-4" aria-hidden="true" />
                  Profile
                </NavLink>
              </>
            )}
          </nav>

          <div className="flex items-center gap-2">
            {isAuthenticated ? (
              <>
                <Link
                  to="/cart"
                  className="inline-flex min-h-[40px] items-center gap-1.5 rounded-md border px-3 text-sm font-medium hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  aria-label={`Cart with ${itemCount} items`}
                >
                  <ShoppingCart className="h-4 w-4" aria-hidden="true" />
                  <span className="hidden sm:inline">Cart</span>
                  {itemCount > 0 && <Badge>{itemCount}</Badge>}
                </Link>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => void handleSignOut()}
                  className="hidden sm:inline-flex"
                >
                  <LogOut className="mr-1.5 h-4 w-4" aria-hidden="true" />
                  Sign out
                </Button>
              </>
            ) : (
              <div className="hidden items-center gap-2 sm:flex">
                <Link to="/login">
                  <Button type="button" variant="outline" size="sm">
                    Log in
                  </Button>
                </Link>
                <Link to="/signup">
                  <Button type="button" size="sm">
                    Sign up
                  </Button>
                </Link>
              </div>
            )}

            <button
              type="button"
              className="inline-flex h-10 w-10 items-center justify-center rounded-md border md:hidden"
              aria-label={mobileOpen ? "Close menu" : "Open menu"}
              aria-expanded={mobileOpen}
              onClick={() => setMobileOpen((prev) => !prev)}
            >
              {mobileOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
            </button>
          </div>
        </div>

        {mobileOpen && (
          <nav
            aria-label="Mobile navigation"
            className="flex flex-col gap-1 border-t bg-background px-4 py-3 md:hidden"
          >
            <NavLink to="/restaurants" className={navLinkClass} onClick={() => setMobileOpen(false)}>
              Restaurants
            </NavLink>
            {isAuthenticated ? (
              <>
                <NavLink to="/dashboard" className={navLinkClass} onClick={() => setMobileOpen(false)}>
                  Dashboard
                </NavLink>
                <NavLink to="/genie" className={navLinkClass} onClick={() => setMobileOpen(false)}>
                  Genie AI
                </NavLink>
                <NavLink to="/cart" className={navLinkClass} onClick={() => setMobileOpen(false)}>
                  Cart ({itemCount})
                </NavLink>
                <NavLink to="/orders" className={navLinkClass} onClick={() => setMobileOpen(false)}>
                  Orders
                </NavLink>
                <NavLink to="/profile" className={navLinkClass} onClick={() => setMobileOpen(false)}>
                  Profile
                </NavLink>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    setMobileOpen(false);
                    void handleSignOut();
                  }}
                >
                  Sign out ({user?.display_name || user?.email || "Account"})
                </Button>
              </>
            ) : (
              <div className="mt-2 flex gap-2">
                <Link to="/login" className="flex-1" onClick={() => setMobileOpen(false)}>
                  <Button type="button" variant="outline" className="w-full">
                    Log in
                  </Button>
                </Link>
                <Link to="/signup" className="flex-1" onClick={() => setMobileOpen(false)}>
                  <Button type="button" className="w-full">
                    Sign up
                  </Button>
                </Link>
              </div>
            )}
          </nav>
        )}
      </header>

      <main id="main-content" className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6 sm:py-8">
        <Outlet />
      </main>

      <footer className="border-t bg-muted/30 py-6 text-center text-xs text-muted-foreground">
        <div className="mx-auto max-w-7xl px-4">
          Twiggy Genie — AI-Powered Food Commerce • Deterministic Safety & Remote MCP (`/mcp`) •
          ETAs are estimates
        </div>
      </footer>
    </div>
  );
}
