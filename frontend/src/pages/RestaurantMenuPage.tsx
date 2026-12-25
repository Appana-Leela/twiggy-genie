import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Clock, Plus, ShieldAlert, Star } from "lucide-react";
import { addCartItem, extractApiError, fetchRestaurantMenu } from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { AllergenBadges, DietBadge, SpiceBadge } from "@/components/DietBadge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Alert } from "@/components/ui/alert";

export function RestaurantMenuPage() {
  const { restaurantId = "" } = useParams();
  const { isAuthenticated } = useAuth();
  const qc = useQueryClient();
  const [jainOnly, setJainOnly] = useState(false);
  const [maxPrice, setMaxPrice] = useState<string>("");
  const [feedback, setFeedback] = useState<{ kind: "success" | "destructive"; text: string } | null>(
    null
  );

  const menuQuery = useQuery({
    queryKey: ["menu", restaurantId, jainOnly, maxPrice, isAuthenticated],
    queryFn: () =>
      fetchRestaurantMenu(restaurantId, {
        jain_only: jainOnly || undefined,
        max_price: maxPrice ? Number(maxPrice) : undefined,
        apply_profile_safety: isAuthenticated,
      }),
    enabled: Boolean(restaurantId),
  });

  const addMutation = useMutation({
    mutationFn: (dishId: string) => addCartItem(dishId, 1),
    onSuccess: (cart) => {
      qc.setQueryData(["cart"], cart);
      setFeedback({ kind: "success", text: `Added to cart. Current total: ₹${cart.pricing.total}` });
    },
    onError: (err) => {
      setFeedback({ kind: "destructive", text: extractApiError(err) });
    },
  });

  if (menuQuery.isLoading) {
    return (
      <div role="status" className="py-12 text-center text-sm text-muted-foreground">
        Loading menu...
      </div>
    );
  }
  if (menuQuery.isError || !menuQuery.data) {
    return (
      <Alert variant="destructive">
        Could not load restaurant menu.{" "}
        <Link to="/restaurants" className="underline">
          Back to discovery
        </Link>
      </Alert>
    );
  }

  const { restaurant, dishes } = menuQuery.data;

  return (
    <div className="space-y-6">
      <Link
        to="/restaurants"
        className="inline-flex items-center gap-1.5 text-sm font-medium text-muted-foreground hover:text-foreground"
      >
        <ArrowLeft className="h-4 w-4" aria-hidden="true" />
        Back to restaurants
      </Link>

      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <CardTitle className="text-2xl">{restaurant.name}</CardTitle>
              <CardDescription className="mt-1">
                {restaurant.cuisine} • {restaurant.city} • Hours: {restaurant.open_hours} • ID:{" "}
                {restaurant.id}
              </CardDescription>
            </div>
            <div className="flex flex-wrap gap-2">
              <Badge variant={restaurant.is_open ? "success" : "destructive"}>
                {restaurant.is_open ? "Open" : "Closed"}
              </Badge>
              <Badge variant="outline" className="gap-1">
                <Star className="h-3 w-3 text-amber-500" aria-hidden="true" />
                {restaurant.rating}
              </Badge>
              {restaurant.estimated_eta_minutes != null && (
                <Badge variant="outline" className="gap-1">
                  <Clock className="h-3 w-3" aria-hidden="true" />
                  Est. {restaurant.estimated_eta_minutes} min
                </Badge>
              )}
            </div>
          </div>
        </CardHeader>
        <CardContent className="space-y-3">
          {!restaurant.is_open && (
            <Alert variant="destructive">
              This restaurant is currently closed and cannot accept new orders.
            </Alert>
          )}
          {restaurant.untrusted_content_warning && (
            <Alert variant="warning" className="flex items-start gap-2">
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <div>
                <strong>Security notice:</strong> Suspicious instruction-like text was detected in
                this restaurant&apos;s description (categories:{" "}
                {restaurant.injection_categories.join(", ")}). Twiggy Genie treats it strictly as
                untrusted data.
              </div>
            </Alert>
          )}
          <p className="text-sm text-muted-foreground">{restaurant.description}</p>
        </CardContent>
      </Card>

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border bg-card p-3">
        <div className="flex flex-wrap items-center gap-4">
          <label className="inline-flex min-h-[40px] items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={jainOnly}
              onChange={(e) => setJainOnly(e.target.checked)}
              className="h-4 w-4 accent-orange-600"
            />
            Jain-friendly only
          </label>
          <label className="inline-flex items-center gap-2 text-sm">
            Max price ₹
            <input
              type="number"
              min={0}
              value={maxPrice}
              onChange={(e) => setMaxPrice(e.target.value)}
              className="w-24 rounded-md border px-2 py-1 text-sm"
              placeholder="Any"
            />
          </label>
        </div>
        {isAuthenticated && (
          <Badge variant="success">Auto-filtered to your safety profile</Badge>
        )}
      </div>

      {feedback && (
        <Alert variant={feedback.kind} aria-live="polite">
          {feedback.text}
        </Alert>
      )}

      {dishes.length === 0 ? (
        <Card>
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            No dishes match these filters (or your dietary/allergen safety profile).
          </CardContent>
        </Card>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {dishes.map((dish) => (
            <Card key={dish.id}>
              <CardContent className="flex flex-col justify-between gap-4 p-5 sm:flex-row sm:items-center">
                <div className="space-y-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="font-semibold">{dish.name}</h2>
                    <span className="text-xs text-muted-foreground">({dish.id})</span>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    <DietBadge vegType={dish.veg_type} jainFriendly={dish.jain_friendly} />
                    <SpiceBadge level={dish.spice_level} />
                    <AllergenBadges allergens={dish.allergens} />
                  </div>
                  <p className="text-xs text-muted-foreground">
                    Prep: {dish.prep_minutes} min • Rating: {dish.rating}
                  </p>
                </div>

                <div className="flex shrink-0 items-center justify-between gap-3 sm:flex-col sm:items-end">
                  <span className="text-lg font-bold">₹{dish.price}</span>
                  {isAuthenticated ? (
                    <Button
                      type="button"
                      size="sm"
                      disabled={!restaurant.is_open || !dish.is_available || addMutation.isPending}
                      onClick={() => addMutation.mutate(dish.id)}
                    >
                      <Plus className="mr-1 h-4 w-4" aria-hidden="true" />
                      Add
                    </Button>
                  ) : (
                    <Link to="/login">
                      <Button type="button" size="sm" variant="outline">
                        Log in to add
                      </Button>
                    </Link>
                  )}
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
