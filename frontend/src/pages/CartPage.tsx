import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Minus, Plus, Trash2 } from "lucide-react";
import { clearCart, extractApiError, fetchCart, removeCartItem, updateCartItem } from "@/lib/api";
import { DietBadge, SpiceBadge } from "@/components/DietBadge";
import { PricingSummary } from "@/components/PricingSummary";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Alert } from "@/components/ui/alert";

export function CartPage() {
  const qc = useQueryClient();
  const cartQuery = useQuery({ queryKey: ["cart"], queryFn: fetchCart });

  const updateMut = useMutation({
    mutationFn: ({ dishId, qty }: { dishId: string; qty: number }) => updateCartItem(dishId, qty),
    onSuccess: (c) => qc.setQueryData(["cart"], c),
  });
  const removeMut = useMutation({
    mutationFn: (dishId: string) => removeCartItem(dishId),
    onSuccess: (c) => qc.setQueryData(["cart"], c),
  });
  const clearMut = useMutation({
    mutationFn: clearCart,
    onSuccess: (c) => qc.setQueryData(["cart"], c),
  });

  if (cartQuery.isLoading) {
    return (
      <div role="status" className="py-12 text-center text-sm text-muted-foreground">
        Loading cart...
      </div>
    );
  }
  if (cartQuery.isError || !cartQuery.data) {
    return <Alert variant="destructive">{extractApiError(cartQuery.error)}</Alert>;
  }

  const cart = cartQuery.data;
  const mutationError = updateMut.error || removeMut.error || clearMut.error;

  if (cart.items.length === 0) {
    return (
      <Card className="mx-auto max-w-xl text-center">
        <CardHeader>
          <CardTitle>Your cart is empty</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <p className="text-sm text-muted-foreground">
            Browse restaurants or ask Genie AI to build a safe meal for you.
          </p>
          <div className="flex justify-center gap-3">
            <Link to="/restaurants">
              <Button type="button" variant="outline">Browse Restaurants</Button>
            </Link>
            <Link to="/genie">
              <Button type="button">Chat with Genie</Button>
            </Link>
          </div>
        </CardContent>
      </Card>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">Your Cart</h1>
          <p className="text-sm text-muted-foreground">
            {cart.restaurant_name} ({cart.restaurant_id}) • Cart v{cart.version}
            {cart.eta ? ` • Est. ${cart.eta.estimated_eta_minutes} min` : ""}
          </p>
        </div>
        <Button type="button" variant="outline" size="sm" onClick={() => clearMut.mutate()}>
          <Trash2 className="mr-1.5 h-4 w-4" aria-hidden="true" />
          Clear Cart
        </Button>
      </div>

      {mutationError && <Alert variant="destructive">{extractApiError(mutationError)}</Alert>}
      {!cart.is_valid && (
        <Alert variant="destructive">
          <ul className="list-disc pl-4">
            {cart.validation_errors.map((err) => (
              <li key={err}>{err}</li>
            ))}
          </ul>
        </Alert>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-3 lg:col-span-2">
          {cart.items.map((item) => (
            <Card key={item.dish_id}>
              <CardContent className="flex flex-wrap items-center justify-between gap-4 p-4">
                <div className="space-y-1.5">
                  <h2 className="font-semibold">
                    {item.name} <span className="text-xs text-muted-foreground">({item.dish_id})</span>
                  </h2>
                  <div className="flex flex-wrap gap-1.5">
                    <DietBadge vegType={item.veg_type} jainFriendly={item.jain_friendly} />
                    <SpiceBadge level={item.spice_level} />
                  </div>
                  <p className="text-xs text-muted-foreground">₹{item.live_unit_price} each</p>
                </div>

                <div className="flex items-center gap-3">
                  <div className="inline-flex items-center rounded-md border">
                    <button
                      type="button"
                      aria-label={`Decrease quantity of ${item.name}`}
                      className="inline-flex h-9 w-9 items-center justify-center hover:bg-muted"
                      onClick={() =>
                        updateMut.mutate({ dishId: item.dish_id, qty: item.quantity - 1 })
                      }
                    >
                      <Minus className="h-4 w-4" />
                    </button>
                    <span className="w-8 text-center text-sm font-semibold">{item.quantity}</span>
                    <button
                      type="button"
                      aria-label={`Increase quantity of ${item.name}`}
                      className="inline-flex h-9 w-9 items-center justify-center hover:bg-muted"
                      onClick={() =>
                        updateMut.mutate({ dishId: item.dish_id, qty: item.quantity + 1 })
                      }
                    >
                      <Plus className="h-4 w-4" />
                    </button>
                  </div>
                  <span className="w-16 text-right font-bold">₹{item.line_total}</span>
                  <button
                    type="button"
                    aria-label={`Remove ${item.name}`}
                    className="inline-flex h-9 w-9 items-center justify-center rounded-md text-red-600 hover:bg-red-50"
                    onClick={() => removeMut.mutate(item.dish_id)}
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </CardContent>
            </Card>
          ))}
        </div>

        <Card className="h-fit">
          <CardHeader>
            <CardTitle>Order Summary</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <PricingSummary pricing={cart.pricing} />
            <Link to="/checkout" className="block">
              <Button type="button" className="min-h-[48px] w-full" disabled={!cart.is_valid}>
                Preview & Confirm Order
              </Button>
            </Link>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
