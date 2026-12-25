import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { extractApiError, fetchOrders } from "@/lib/api";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Alert } from "@/components/ui/alert";

export function OrderHistoryPage() {
  const ordersQuery = useQuery({ queryKey: ["orders"], queryFn: fetchOrders });

  if (ordersQuery.isLoading) {
    return (
      <div role="status" className="py-12 text-center text-sm text-muted-foreground">
        Loading order history...
      </div>
    );
  }
  if (ordersQuery.isError) {
    return <Alert variant="destructive">{extractApiError(ordersQuery.error)}</Alert>;
  }

  const orders = ordersQuery.data ?? [];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold tracking-tight">Order History</h1>
        <p className="text-sm text-muted-foreground">All orders placed by your account.</p>
      </div>

      {orders.length === 0 ? (
        <Card>
          <CardContent className="space-y-3 py-10 text-center text-sm text-muted-foreground">
            <p>You have not placed any orders yet.</p>
            <Link to="/restaurants">
              <Button type="button" variant="outline">Browse Restaurants</Button>
            </Link>
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-3">
          {orders.map((order) => (
            <Card key={order.id}>
              <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 pb-3">
                <div>
                  <CardTitle className="text-lg">{order.order_number}</CardTitle>
                  <CardDescription>
                    Restaurant {order.restaurant_id} •{" "}
                    {new Date(order.created_at).toLocaleString()}
                  </CardDescription>
                </div>
                <Badge variant={order.status === "CANCELLED" ? "destructive" : "success"}>
                  {order.status}
                </Badge>
              </CardHeader>
              <CardContent className="flex flex-wrap items-center justify-between gap-3 text-sm">
                <span>
                  {order.items.map((i) => `${i.quantity}× ${i.dish_name_snapshot}`).join(", ")}
                </span>
                <div className="flex items-center gap-3">
                  <span className="font-bold">₹{order.pricing.total}</span>
                  <Link to={`/orders/${order.id}/track`}>
                    <Button type="button" size="sm" variant="outline">
                      Track / Details
                    </Button>
                  </Link>
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
