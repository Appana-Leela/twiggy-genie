import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ShieldCheck } from "lucide-react";
import { extractApiError, placeOrder, previewOrder } from "@/lib/api";
import type { OrderPreview } from "@/types/api";
import { PricingSummary } from "@/components/PricingSummary";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Alert } from "@/components/ui/alert";

export function CheckoutPage() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [preview, setPreview] = useState<OrderPreview | null>(null);
  const [explicitYes, setExplicitYes] = useState(false);

  const previewMut = useMutation({
    mutationFn: () => previewOrder(),
    onSuccess: (data) => {
      setPreview(data);
      setExplicitYes(false);
    },
  });

  const placeMut = useMutation({
    mutationFn: (confirmationId: string) => placeOrder(confirmationId),
    onSuccess: (order) => {
      void qc.invalidateQueries({ queryKey: ["cart"] });
      void qc.invalidateQueries({ queryKey: ["orders"] });
      navigate(`/orders/${order.id}/track`, { replace: true });
    },
  });

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <div>
        <h1 className="text-3xl font-bold tracking-tight">Order Confirmation</h1>
        <p className="text-sm text-muted-foreground">
          Generate a single-use cryptographic preview, review all warnings, and confirm explicitly
          before placing your order.
        </p>
      </div>

      {previewMut.error && <Alert variant="destructive">{extractApiError(previewMut.error)}</Alert>}
      {placeMut.error && <Alert variant="destructive">{extractApiError(placeMut.error)}</Alert>}

      {!preview ? (
        <Card>
          <CardHeader>
            <CardTitle>Step 1: Validate & Preview Your Cart</CardTitle>
            <CardDescription>
              Revalidates open status, diet, allergens, live prices, ETA, and budget on the backend.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex gap-3">
            <Button
              type="button"
              onClick={() => previewMut.mutate()}
              disabled={previewMut.isPending}
            >
              {previewMut.isPending ? "Generating preview..." : "Generate Order Preview"}
            </Button>
            <Link to="/cart">
              <Button type="button" variant="outline">Back to Cart</Button>
            </Link>
          </CardContent>
        </Card>
      ) : (
        <Card>
          <CardHeader>
            <CardTitle>{preview.restaurant_name}</CardTitle>
            <CardDescription>
              Est. delivery {preview.eta.estimated_eta_minutes} min ({preview.eta.distance_km} km) •
              Expires {new Date(preview.expires_at).toLocaleTimeString()}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-5">
            <ul className="divide-y rounded-md border">
              {preview.items.map((item) => (
                <li key={item.dish_id} className="flex justify-between p-3 text-sm">
                  <span>
                    {item.quantity}× {item.name} ({item.dish_id})
                  </span>
                  <span className="font-medium">₹{item.line_total}</span>
                </li>
              ))}
            </ul>

            <PricingSummary pricing={preview.pricing} />

            {preview.warnings.length > 0 && (
              <Alert variant="warning">
                <ul className="list-disc space-y-1 pl-4">
                  {preview.warnings.map((w) => (
                    <li key={w}>{w}</li>
                  ))}
                </ul>
              </Alert>
            )}

            {preview.requires_high_value_confirm && (
              <Alert variant="warning" className="space-y-3">
                <p className="font-semibold">
                  Mandatory authenticated browser approval required (total exceeds ₹
                  {preview.high_value_threshold_inr})
                </p>
                <Link to={`/confirm-high-value/${preview.confirmation_record_id}`}>
                  <Button type="button" variant="outline" size="sm">
                    <ShieldCheck className="mr-1.5 h-4 w-4" aria-hidden="true" />
                    Open High-Value Approval Page
                  </Button>
                </Link>
              </Alert>
            )}

            <label className="flex items-start gap-2 rounded-md border p-3 text-sm">
              <input
                type="checkbox"
                checked={explicitYes}
                onChange={(e) => setExplicitYes(e.target.checked)}
                className="mt-0.5 h-4 w-4 accent-orange-600"
              />
              <span>
                <strong>Yes, I confirm</strong> placing this order for{" "}
                <strong>₹{preview.pricing.total}</strong> total payable.
              </span>
            </label>

            <div className="flex flex-wrap gap-3">
              <Button
                type="button"
                className="min-h-[48px]"
                disabled={!explicitYes || placeMut.isPending}
                onClick={() => placeMut.mutate(preview.confirmation_id)}
              >
                {placeMut.isPending
                  ? "Placing order..."
                  : `Place Order (₹${preview.pricing.total})`}
              </Button>
              <Button
                type="button"
                variant="outline"
                onClick={() => previewMut.mutate()}
                disabled={previewMut.isPending}
              >
                Refresh Preview
              </Button>
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
