import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ClipboardList, ShoppingCart, Sparkles, Store, User } from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";
import { fetchCart, fetchOrders } from "@/lib/api";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

export function DashboardPage() {
  const { user } = useAuth();
  const cartQuery = useQuery({ queryKey: ["cart"], queryFn: fetchCart });
  const ordersQuery = useQuery({ queryKey: ["orders"], queryFn: fetchOrders });

  const activeOrders = (ordersQuery.data ?? []).filter(
    (o) => o.status !== "DELIVERED" && o.status !== "CANCELLED"
  );
  const cartCount = cartQuery.data?.items.reduce((s, i) => s + i.quantity, 0) ?? 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">
            Welcome, {user?.display_name || user?.email || "Foodie"}
          </h1>
          <div className="mt-2 flex flex-wrap gap-2">
            <Badge variant="success">Diet: {user?.diet}</Badge>
            <Badge variant="outline">City: {user?.default_city || "Not set"}</Badge>
            {user?.default_budget != null && (
              <Badge variant="outline">Budget: ₹{user.default_budget}</Badge>
            )}
            {(user?.allergens ?? []).map((a) => (
              <Badge key={a} variant="warning">
                Avoids: {a.replace("_", " ")}
              </Badge>
            ))}
          </div>
        </div>
        <Link to="/genie">
          <Button type="button">
            <Sparkles className="mr-2 h-4 w-4" aria-hidden="true" />
            Ask Genie to Order
          </Button>
        </Link>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <ShoppingCart className="h-4 w-4 text-primary" aria-hidden="true" />
              Active Cart
            </CardTitle>
            <CardDescription>{cartCount} item(s)</CardDescription>
          </CardHeader>
          <CardContent>
            <p className="text-2xl font-bold">₹{cartQuery.data?.pricing.total ?? "0"}</p>
            <Link to="/cart" className="mt-3 inline-block text-sm font-medium text-primary hover:underline">
              Open cart →
            </Link>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <ClipboardList className="h-4 w-4 text-primary" aria-hidden="true" />
              Active Orders
            </CardTitle>
            <CardDescription>{ordersQuery.data?.length ?? 0} total order(s)</CardDescription>
          </CardHeader>
          <CardContent>
            <p className="text-2xl font-bold">{activeOrders.length}</p>
            <Link to="/orders" className="mt-3 inline-block text-sm font-medium text-primary hover:underline">
              View orders →
            </Link>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <Store className="h-4 w-4 text-primary" aria-hidden="true" />
              Discover
            </CardTitle>
            <CardDescription>120 real dataset restaurants</CardDescription>
          </CardHeader>
          <CardContent>
            <Link to="/restaurants" className="text-sm font-medium text-primary hover:underline">
              Search restaurants →
            </Link>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <User className="h-4 w-4 text-primary" aria-hidden="true" />
              Safety Profile
            </CardTitle>
            <CardDescription>Diet, allergens & addresses</CardDescription>
          </CardHeader>
          <CardContent>
            <Link to="/profile" className="text-sm font-medium text-primary hover:underline">
              Manage profile →
            </Link>
          </CardContent>
        </Card>
      </div>

      {activeOrders.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Orders in progress</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            {activeOrders.map((order) => (
              <div
                key={order.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-md border p-3"
              >
                <div>
                  <p className="font-semibold">{order.order_number}</p>
                  <p className="text-xs text-muted-foreground">
                    Restaurant {order.restaurant_id} • Est. {order.estimated_eta_minutes} min • ₹
                    {order.pricing.total}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <Badge>{order.status}</Badge>
                  <Link to={`/orders/${order.id}/track`}>
                    <Button type="button" size="sm" variant="outline">
                      Track
                    </Button>
                  </Link>
                </div>
              </div>
            ))}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
