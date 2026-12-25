import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Clock, ShieldAlert, Star } from "lucide-react";
import { fetchRestaurants, type RestaurantQueryParams } from "@/lib/api";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Alert } from "@/components/ui/alert";

const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Pune", "Chennai"];
const CUISINES = [
  "South Indian",
  "North Indian",
  "Chinese",
  "Biryani",
  "Street Food",
  "Healthy",
  "Desserts",
  "Seafood",
];

export function RestaurantsPage() {
  const [draft, setDraft] = useState<RestaurantQueryParams>({
    query: "",
    city: "",
    cuisine: "",
    open_only: false,
    veg_only: false,
  });
  const [applied, setApplied] = useState<RestaurantQueryParams>({});

  const query = useQuery({
    queryKey: ["restaurants", applied],
    queryFn: () => fetchRestaurants(applied),
  });

  const handleSearch = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setApplied({ ...draft });
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold tracking-tight">Discover Restaurants</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Browse all 120 dataset-backed restaurants across 6 cities. Closed restaurants cannot accept
          orders, and untrusted description warnings are flagged automatically.
        </p>
      </div>

      <search>
        <form
          onSubmit={handleSearch}
          className="grid gap-4 rounded-xl border bg-card p-4 sm:grid-cols-2 lg:grid-cols-4"
        >
          <div className="space-y-1.5">
            <Label htmlFor="rest-q">Search</Label>
            <Input
              id="rest-q"
              type="search"
              placeholder="Name or cuisine..."
              value={draft.query ?? ""}
              onChange={(e) => setDraft((p) => ({ ...p, query: e.target.value }))}
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="rest-city">City</Label>
            <select
              id="rest-city"
              value={draft.city ?? ""}
              onChange={(e) => setDraft((p) => ({ ...p, city: e.target.value }))}
              className="flex min-h-[44px] w-full rounded-md border border-input bg-background px-3 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <option value="">All cities</option>
              {CITIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="rest-cuisine">Cuisine</Label>
            <select
              id="rest-cuisine"
              value={draft.cuisine ?? ""}
              onChange={(e) => setDraft((p) => ({ ...p, cuisine: e.target.value }))}
              className="flex min-h-[44px] w-full rounded-md border border-input bg-background px-3 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <option value="">All cuisines</option>
              {CUISINES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="rest-price">Max Price Band</Label>
            <select
              id="rest-price"
              value={draft.max_price_band ?? ""}
              onChange={(e) =>
                setDraft((p) => ({
                  ...p,
                  max_price_band: e.target.value ? Number(e.target.value) : undefined,
                }))
              }
              className="flex min-h-[44px] w-full rounded-md border border-input bg-background px-3 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <option value="">Any price</option>
              <option value="1">₹ (Budget)</option>
              <option value="2">₹₹ (Moderate)</option>
              <option value="3">₹₹₹ (Premium)</option>
            </select>
          </div>

          <div className="flex flex-wrap items-center gap-4 sm:col-span-2 lg:col-span-3">
            <label className="inline-flex min-h-[40px] items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={Boolean(draft.open_only)}
                onChange={(e) => setDraft((p) => ({ ...p, open_only: e.target.checked }))}
                className="h-4 w-4 accent-orange-600"
              />
              Open now only
            </label>
            <label className="inline-flex min-h-[40px] items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={Boolean(draft.veg_only)}
                onChange={(e) => setDraft((p) => ({ ...p, veg_only: e.target.checked }))}
                className="h-4 w-4 accent-orange-600"
              />
              Has Veg dishes
            </label>
          </div>

          <div className="flex justify-end gap-2">
            <Button
              type="button"
              variant="outline"
              onClick={() => {
                setDraft({ query: "", city: "", cuisine: "", open_only: false, veg_only: false });
                setApplied({});
              }}
            >
              Reset
            </Button>
            <Button type="submit">Apply Filters</Button>
          </div>
        </form>
      </search>

      {query.isLoading && (
        <div role="status" className="py-12 text-center text-sm text-muted-foreground">
          Loading restaurants...
        </div>
      )}

      {query.isError && (
        <Alert variant="destructive">Could not load restaurants. Ensure the backend is running.</Alert>
      )}

      {query.data && query.data.length === 0 && (
        <Card>
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            No restaurants matched your filters.
          </CardContent>
        </Card>
      )}

      {query.data && query.data.length > 0 && (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {query.data.map((r) => (
            <Card key={r.id} className="flex flex-col">
              <CardHeader className="pb-3">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <CardTitle className="text-lg">{r.name}</CardTitle>
                    <CardDescription>
                      {r.cuisine} • {r.city} • {r.id}
                    </CardDescription>
                  </div>
                  <Badge variant={r.is_open ? "success" : "destructive"}>
                    {r.is_open ? "Open" : "Closed"}
                  </Badge>
                </div>
              </CardHeader>
              <CardContent className="flex flex-1 flex-col justify-between gap-4">
                <div className="space-y-2">
                  <div className="flex flex-wrap gap-2 text-xs">
                    <Badge variant="outline" className="gap-1">
                      <Star className="h-3 w-3 text-amber-500" aria-hidden="true" />
                      {r.rating}
                    </Badge>
                    <Badge variant="outline">{"₹".repeat(r.price_band)}</Badge>
                    {r.estimated_eta_minutes != null && (
                      <Badge variant="outline" className="gap-1">
                        <Clock className="h-3 w-3" aria-hidden="true" />
                        Est. {r.estimated_eta_minutes} min
                      </Badge>
                    )}
                    {r.untrusted_content_warning && (
                      <Badge variant="warning" className="gap-1">
                        <ShieldAlert className="h-3 w-3" aria-hidden="true" />
                        Untrusted Text Flagged
                      </Badge>
                    )}
                  </div>
                  <p className="line-clamp-2 text-xs text-muted-foreground">{r.description}</p>
                </div>

                <Link to={`/restaurants/${r.id}`}>
                  <Button type="button" variant="outline" className="w-full">
                    View Menu
                  </Button>
                </Link>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
