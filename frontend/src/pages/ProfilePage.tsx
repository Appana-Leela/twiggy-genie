import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Trash2 } from "lucide-react";
import {
  createAddress,
  deleteAddress,
  extractApiError,
  fetchAddresses,
  fetchPreferences,
  fetchProfile,
  updatePreference,
  updateProfile,
} from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import type { DietType } from "@/types/api";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Alert } from "@/components/ui/alert";

const ALLERGENS = ["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"];
const DIETS: DietType[] = ["veg", "nonveg", "jain", "eggetarian"];
const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Pune", "Chennai"];

export function ProfilePage() {
  const qc = useQueryClient();
  const { refreshUser } = useAuth();

  const profileQuery = useQuery({ queryKey: ["profile"], queryFn: fetchProfile });
  const addressesQuery = useQuery({ queryKey: ["addresses"], queryFn: fetchAddresses });
  const prefsQuery = useQuery({ queryKey: ["preferences"], queryFn: fetchPreferences });

  const [displayName, setDisplayName] = useState("");
  const [diet, setDiet] = useState<DietType>("veg");
  const [allergens, setAllergens] = useState<string[]>([]);
  const [defaultCity, setDefaultCity] = useState("Bengaluru");
  const [defaultBudget, setDefaultBudget] = useState("");
  const [profileNotice, setProfileNotice] = useState<string | null>(null);

  const [addrLabel, setAddrLabel] = useState("Home");
  const [addrLine1, setAddrLine1] = useState("");
  const [addrCity, setAddrCity] = useState("Bengaluru");
  const [addrLat, setAddrLat] = useState("12.9680");
  const [addrLng, setAddrLng] = useState("77.5871");
  const [favCuisine, setFavCuisine] = useState("");

  useEffect(() => {
    if (!profileQuery.data) return;
    setDisplayName(profileQuery.data.display_name || "");
    setDiet(profileQuery.data.diet);
    setAllergens(profileQuery.data.allergens || []);
    setDefaultCity(profileQuery.data.default_city || "Bengaluru");
    setDefaultBudget(
      profileQuery.data.default_budget != null ? String(profileQuery.data.default_budget) : ""
    );
  }, [profileQuery.data]);

  const saveProfileMut = useMutation({
    mutationFn: () =>
      updateProfile({
        display_name: displayName.trim() || null,
        diet,
        allergens,
        default_city: defaultCity || null,
        default_budget: defaultBudget ? Number(defaultBudget) : null,
      }),
    onSuccess: async (updated) => {
      qc.setQueryData(["profile"], updated);
      await refreshUser();
      setProfileNotice("Safety profile saved.");
    },
  });

  const addAddrMut = useMutation({
    mutationFn: () =>
      createAddress({
        label: addrLabel.trim(),
        line1: addrLine1.trim(),
        city: addrCity,
        lat: Number(addrLat),
        lng: Number(addrLng),
        is_default: true,
      }),
    onSuccess: () => {
      setAddrLine1("");
      void qc.invalidateQueries({ queryKey: ["addresses"] });
    },
  });

  const delAddrMut = useMutation({
    mutationFn: (id: string) => deleteAddress(id),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["addresses"] }),
  });

  const savePrefMut = useMutation({
    mutationFn: () => updatePreference("favorite_cuisine", favCuisine.trim()),
    onSuccess: (prefs) => {
      qc.setQueryData(["preferences"], prefs);
      setFavCuisine("");
    },
  });

  const toggleAllergen = (item: string) => {
    setAllergens((prev) =>
      prev.includes(item) ? prev.filter((a) => a !== item) : [...prev, item]
    );
  };

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div>
        <h1 className="text-3xl font-bold tracking-tight">Profile & Preferences</h1>
        <p className="text-sm text-muted-foreground">
          Diet and allergens are enforced strictly on the backend at every search, cart, preview,
          and order checkpoint.
        </p>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Safety Profile</CardTitle>
          <CardDescription>Hard constraints enforced across REST, Genie, and MCP.</CardDescription>
        </CardHeader>
        <CardContent>
          {profileNotice && <Alert variant="success" className="mb-4">{profileNotice}</Alert>}
          {saveProfileMut.error && (
            <Alert variant="destructive" className="mb-4">{extractApiError(saveProfileMut.error)}</Alert>
          )}
          <form
            className="space-y-5"
            onSubmit={(e) => {
              e.preventDefault();
              setProfileNotice(null);
              saveProfileMut.mutate();
            }}
          >
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="prof-name">Display name</Label>
                <Input
                  id="prof-name"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="prof-city">Default city</Label>
                <select
                  id="prof-city"
                  value={defaultCity}
                  onChange={(e) => setDefaultCity(e.target.value)}
                  className="flex min-h-[44px] w-full rounded-md border border-input bg-background px-3 text-sm"
                >
                  {CITIES.map((c) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                </select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="prof-budget">Default budget (INR)</Label>
                <Input
                  id="prof-budget"
                  type="number"
                  min={0}
                  value={defaultBudget}
                  onChange={(e) => setDefaultBudget(e.target.value)}
                />
              </div>
            </div>

            <fieldset className="space-y-2">
              <legend className="text-sm font-medium">Diet</legend>
              <div className="flex flex-wrap gap-3">
                {DIETS.map((d) => (
                  <label key={d} className="inline-flex min-h-[40px] items-center gap-2 rounded-md border px-3 text-sm">
                    <input
                      type="radio"
                      name="diet"
                      value={d}
                      checked={diet === d}
                      onChange={() => setDiet(d)}
                      className="accent-orange-600"
                    />
                    <span className="capitalize">{d}</span>
                  </label>
                ))}
              </div>
            </fieldset>

            <fieldset className="space-y-2">
              <legend className="text-sm font-medium">Declared allergens</legend>
              <div className="flex flex-wrap gap-2">
                {ALLERGENS.map((a) => (
                  <label key={a} className="inline-flex min-h-[40px] items-center gap-2 rounded-md border px-3 text-sm">
                    <input
                      type="checkbox"
                      checked={allergens.includes(a)}
                      onChange={() => toggleAllergen(a)}
                      className="accent-orange-600"
                    />
                    <span className="capitalize">{a.replace("_", " ")}</span>
                  </label>
                ))}
              </div>
            </fieldset>

            <Button type="submit" disabled={saveProfileMut.isPending}>
              {saveProfileMut.isPending ? "Saving..." : "Save Safety Profile"}
            </Button>
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Delivery Addresses</CardTitle>
          <CardDescription>Used for deterministic Haversine delivery ETA estimates.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {(addressesQuery.data ?? []).map((addr) => (
            <div key={addr.id} className="flex flex-wrap items-center justify-between gap-2 rounded-md border p-3 text-sm">
              <div>
                <p className="font-semibold">
                  {addr.label} {addr.is_default && <Badge variant="success" className="ml-1">Default</Badge>}
                </p>
                <p className="text-xs text-muted-foreground">
                  {addr.line1}, {addr.city} ({addr.lat}, {addr.lng})
                </p>
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => delAddrMut.mutate(addr.id)}
              >
                <Trash2 className="h-4 w-4" aria-hidden="true" />
              </Button>
            </div>
          ))}

          <form
            className="grid gap-3 border-t pt-4 sm:grid-cols-2"
            onSubmit={(e) => {
              e.preventDefault();
              addAddrMut.mutate();
            }}
          >
            <div className="space-y-1">
              <Label htmlFor="addr-label">Label</Label>
              <Input id="addr-label" value={addrLabel} onChange={(e) => setAddrLabel(e.target.value)} required />
            </div>
            <div className="space-y-1">
              <Label htmlFor="addr-city">City</Label>
              <select
                id="addr-city"
                value={addrCity}
                onChange={(e) => setAddrCity(e.target.value)}
                className="flex min-h-[44px] w-full rounded-md border border-input bg-background px-3 text-sm"
              >
                {CITIES.map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </select>
            </div>
            <div className="space-y-1 sm:col-span-2">
              <Label htmlFor="addr-line1">Street address</Label>
              <Input
                id="addr-line1"
                autoComplete="street-address"
                value={addrLine1}
                onChange={(e) => setAddrLine1(e.target.value)}
                required
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="addr-lat">Latitude</Label>
              <Input id="addr-lat" value={addrLat} onChange={(e) => setAddrLat(e.target.value)} required />
            </div>
            <div className="space-y-1">
              <Label htmlFor="addr-lng">Longitude</Label>
              <Input id="addr-lng" value={addrLng} onChange={(e) => setAddrLng(e.target.value)} required />
            </div>
            <div className="sm:col-span-2">
              <Button type="submit" disabled={addAddrMut.isPending}>
                Add Address
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Soft Preference Memory (Genie)</CardTitle>
          <CardDescription>Cannot override diet or allergens.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="flex flex-wrap gap-2">
            {Object.entries(prefsQuery.data ?? {}).map(([k, v]) => (
              <Badge key={k} variant="outline">
                {k}: {String(v)}
              </Badge>
            ))}
          </div>
          <form
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (favCuisine.trim()) savePrefMut.mutate();
            }}
          >
            <Input
              aria-label="Favorite cuisine"
              placeholder="e.g., South Indian"
              value={favCuisine}
              onChange={(e) => setFavCuisine(e.target.value)}
            />
            <Button type="submit" variant="outline">Save Cuisine</Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
