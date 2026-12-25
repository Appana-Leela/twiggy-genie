import { useEffect } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, CheckCircle2, Clock, XCircle } from "lucide-react";
import { cancelOrder, extractApiError, trackOrder } from "@/lib/api";
import { supabase } from "@/lib/supabase";
import type { OrderStatus } from "@/types/api";
import { PricingSummary } from "@/components/PricingSummary";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Alert } from "@/components/ui/alert";

const LIFECYCLE_STEPS: OrderStatus[] = [
  "PLACED",
  "ACCEPTED",
  "PREPARING",
  "OUT_FOR_DELIVERY",
  "DELIVERED",
];

const CANCELLABLE: Set<OrderStatus> = new Set(["PLACED", "ACCEPTED", "PREPARING"]);

export function OrderTrackingPage() {
  const { orderId = "" } = useParams();
  const qc = useQueryClient();

  const orderQuery = useQuery({
    queryKey: ["order-track", orderId],
    queryFn: () => trackOrder(orderId),
    enabled: Boolean(orderId),
    // Fallback polling keeps status live even when Supabase Realtime is not configured.
    refetchInterval: (q) => {
      const s = q.state.data?.status;
      return s === "DELIVERED" || s === "CANCELLED" ? false : 5000;
    },
  });

  useEffect(() => {
    if (!supabase || !orderId) return;
    const channel = supabase
      .channel(`order-events-${orderId}`)
      .on(
        "postgres_changes",
        { event: "INSERT", schema: "public", table: "order_events", filter: `order_id=eq.${orderId}` },
        () => {
          void qc.invalidateQueries({ queryKey: ["order-track", orderId] });
          void qc.invalidateQueries({ queryKey: ["orders"] });
        }
      )
      .subscribe();
    return () => {
      void supabase?.removeChannel(channel);
    };
  }, [orderId, qc]);

  const cancelMut = useMutation({
    mutationFn: () => cancelOrder(orderId, "Cancelled by user"),
    onSuccess: (updated) => {
      qc.setQueryData(["order-track", orderId], updated);
      void qc.invalidateQueries({ queryKey: ["orders"] });
    },
  });

  if (orderQuery.isLoading) {
    return (
      <div role="status" className="py-12 text-center text-sm text-muted-foreground">
        Loading order status...
      </div>
    );
  }
  if (orderQuery.isError || !orderQuery.data) {
    return <Alert variant="destructive">{extractApiError(orderQuery.error)}</Alert>;
  }

  const order = orderQuery.data;
  const activeIndex = LIFECYCLE_STEPS.indexOf(order.status);

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <Link
        to="/orders"
        className="inline-flex items-center gap-1.5 text-sm font-medium text-muted-foreground hover:text-foreground"
      >
        <ArrowLeft className="h-4 w-4" aria-hidden="true" />
        All orders
      </Link>

      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle className="text-2xl">{order.order_number}</CardTitle>
              <CardDescription>
                Restaurant {order.restaurant_id} • Est. {order.estimated_eta_minutes} min (
                {order.distance_km} km)
              </CardDescription>
            </div>
            <Badge variant={order.status === "CANCELLED" ? "destructive" : "success"}>
              {order.status}
            </Badge>
          </div>
        </CardHeader>
        <CardContent className="space-y-6">
          {order.status === "CANCELLED" ? (
            <Alert variant="destructive" className="flex items-center gap-2">
              <XCircle className="h-4 w-4" aria-hidden="true" />
              Order cancelled: {order.cancelled_reason || "Cancelled by user"}
            </Alert>
          ) : (
            <ol className="grid gap-2 sm:grid-cols-5" aria-label="Order progress">
              {LIFECYCLE_STEPS.map((step, idx) => {
                const done = idx <= activeIndex;
                return (
                  <li
                    key={step}
                    aria-current={idx === activeIndex ? "step" : undefined}
                    className={`flex flex-col items-center rounded-md border p-3 text-center text-xs ${
                      done ? "border-emerald-300 bg-emerald-50 text-emerald-900" : "text-muted-foreground"
                    }`}
                  >
                    {done ? (
                      <CheckCircle2 className="mb-1 h-4 w-4" aria-hidden="true" />
                    ) : (
                      <Clock className="mb-1 h-4 w-4" aria-hidden="true" />
                    )}
                    <span className="font-medium">{step.replace(/_/g, " ")}</span>
                  </li>
                );
              })}
            </ol>
          )}

          {cancelMut.error && <Alert variant="destructive">{extractApiError(cancelMut.error)}</Alert>}

          <div>
            <h2 className="mb-2 font-semibold">Items</h2>
            <ul className="divide-y rounded-md border">
              {order.items.map((item, idx) => (
                <li key={`${item.dish_id}-${idx}`} className="flex justify-between p-3 text-sm">
                  <span>
                    {item.quantity}× {item.dish_name_snapshot}
                  </span>
                  <span className="font-medium">₹{item.line_total}</span>
                </li>
              ))}
            </ul>
          </div>

          <PricingSummary pricing={order.pricing} />

          <div>
            <h2 className="mb-2 font-semibold">Timeline</h2>
            <ol className="space-y-2 border-l-2 pl-4 text-sm">
              {order.events.map((ev, idx) => (
                <li key={idx}>
                  <p className="font-medium">{ev.to_status.replace(/_/g, " ")}</p>
                  <p className="text-xs text-muted-foreground">
                    {ev.message} • {new Date(ev.created_at).toLocaleTimeString()}
                  </p>
                </li>
              ))}
            </ol>
          </div>

          {CANCELLABLE.has(order.status) && (
            <Button
              type="button"
              variant="outline"
              disabled={cancelMut.isPending}
              onClick={() => cancelMut.mutate()}
            >
              {cancelMut.isPending ? "Cancelling..." : "Cancel Order"}
            </Button>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
