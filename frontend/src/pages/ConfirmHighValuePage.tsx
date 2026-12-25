import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ShieldCheck } from "lucide-react";
import {
  approveHighValueOrder,
  extractApiError,
  fetchHighValueApprovalView,
} from "@/lib/api";
import { AllergenBadges, DietBadge } from "@/components/DietBadge";
import { PricingSummary } from "@/components/PricingSummary";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Alert } from "@/components/ui/alert";

/**
 * Strictly READ-ONLY on mount/GET. Opening this page NEVER approves an order.
 * Approval requires an explicit button click sending POST + CSRF token + snapshot hash.
 */
export function ConfirmHighValuePage() {
  const { confirmationRecordId = "" } = useParams();

  const viewQuery = useQuery({
    queryKey: ["high-value-approval", confirmationRecordId],
    queryFn: () => fetchHighValueApprovalView(confirmationRecordId),
    enabled: Boolean(confirmationRecordId),
    retry: false,
  });

  const approveMut = useMutation({
    mutationFn: () => {
      if (!viewQuery.data) throw new Error("Approval snapshot not loaded.");
      return approveHighValueOrder({
        confirmation_record_id: viewQuery.data.view.confirmation_record_id,
        cart_snapshot_hash: viewQuery.data.view.cart_snapshot_hash,
        csrfToken: viewQuery.data.csrfToken,
      });
    },
    onSuccess: () => {
      void viewQuery.refetch();
    },
  });

  if (viewQuery.isLoading) {
    return (
      <div role="status" className="py-12 text-center text-sm text-muted-foreground">
        Loading order approval snapshot...
      </div>
    );
  }
  if (viewQuery.isError || !viewQuery.data) {
    return <Alert variant="destructive">{extractApiError(viewQuery.error)}</Alert>;
  }

  const { view } = viewQuery.data;
  const canApprove = view.status === "pending_approval" && !view.already_approved;

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <div>
        <div className="flex items-center gap-2">
          <ShieldCheck className="h-7 w-7 text-primary" aria-hidden="true" />
          <h1 className="text-3xl font-bold tracking-tight">High-Value Order Approval</h1>
        </div>
        <p className="mt-1 text-sm text-muted-foreground">
          Opening this page does <strong>not</strong> approve your order. Review every detail below
          before clicking Approve.
        </p>
      </div>

      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle>{view.restaurant_name || view.restaurant_id}</CardTitle>
              <CardDescription>
                Deliver to: {String(view.delivery_address.line1 ?? "")},{" "}
                {String(view.delivery_address.city ?? "")}
              </CardDescription>
            </div>
            <Badge variant={view.already_approved ? "success" : "warning"}>{view.status}</Badge>
          </div>
        </CardHeader>
        <CardContent className="space-y-5">
          <Alert variant="warning">
            <ul className="list-disc space-y-1 pl-4">
              {view.warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          </Alert>

          <ul className="divide-y rounded-md border">
            {view.items.map((item) => (
              <li key={item.dish_id} className="space-y-1.5 p-3 text-sm">
                <div className="flex justify-between font-medium">
                  <span>
                    {item.quantity}× {item.name} ({item.dish_id})
                  </span>
                  <span>₹{item.line_total}</span>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  <DietBadge vegType={item.veg_type} jainFriendly={item.jain_friendly} />
                  <AllergenBadges allergens={item.allergens} />
                </div>
              </li>
            ))}
          </ul>

          <PricingSummary pricing={view.pricing} />

          {approveMut.error && (
            <Alert variant="destructive">{extractApiError(approveMut.error)}</Alert>
          )}

          {view.already_approved ? (
            <Alert variant="success">
              Approved! You can now return to Checkout or your MCP/Genie client to complete order
              placement.
            </Alert>
          ) : (
            <Button
              type="button"
              className="min-h-[48px] w-full"
              disabled={!canApprove || approveMut.isPending}
              onClick={() => approveMut.mutate()}
            >
              {approveMut.isPending
                ? "Recording approval..."
                : `Approve Order Above ₹2,000 (₹${view.pricing.total})`}
            </Button>
          )}

          <div className="flex justify-between text-sm">
            <Link to="/checkout" className="text-primary hover:underline">
              ← Return to Checkout
            </Link>
            <Link to="/cart" className="text-muted-foreground hover:underline">
              Modify Cart
            </Link>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
