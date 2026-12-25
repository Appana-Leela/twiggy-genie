import { Link } from "react-router-dom";
import { ShieldCheck, Sparkles, Store, Truck } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";

export function LandingPage() {
  return (
    <div className="space-y-12 py-4">
      <section className="rounded-2xl border bg-gradient-to-br from-orange-50 via-background to-amber-50/60 px-6 py-12 text-center sm:px-12 sm:py-16">
        <Badge variant="outline" className="mb-4">
          AI-Powered Food Commerce • 6 Indian Cities • 120 Restaurants
        </Badge>
        <h1 className="mx-auto max-w-3xl text-4xl font-extrabold tracking-tight sm:text-5xl">
          Order safe, delicious food with <span className="text-primary">Twiggy Genie</span>
        </h1>
        <p className="mx-auto mt-4 max-w-2xl text-base text-muted-foreground sm:text-lg">
          Chat naturally with Genie or browse curated menus across Bengaluru, Mumbai, Delhi,
          Hyderabad, Chennai, and Pune. Every dish is deterministically validated against your diet,
          allergens, and budget before you confirm.
        </p>
        <div className="mt-8 flex flex-wrap justify-center gap-3">
          <Link to="/genie">
            <Button type="button">
              <Sparkles className="mr-2 h-4 w-4" aria-hidden="true" />
              Order with Genie AI
            </Button>
          </Link>
          <Link to="/restaurants">
            <Button type="button" variant="outline">
              <Store className="mr-2 h-4 w-4" aria-hidden="true" />
              Browse Restaurants
            </Button>
          </Link>
        </div>
      </section>

      <section aria-labelledby="features-heading" className="space-y-6">
        <h2 id="features-heading" className="text-center text-2xl font-bold tracking-tight">
          Built for safety, transparency, and real-world MCP clients
        </h2>
        <div className="grid gap-4 md:grid-cols-3">
          <Card>
            <CardHeader>
              <ShieldCheck className="mb-2 h-7 w-7 text-primary" aria-hidden="true" />
              <CardTitle>Deterministic Safety Engine</CardTitle>
            </CardHeader>
            <CardContent className="text-sm text-muted-foreground">
              Backend enforces veg, jain, eggetarian, and non-veg rules, fails closed on missing
              allergens, blocks closed restaurants, and protects against prompt injections.
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <Sparkles className="mb-2 h-7 w-7 text-primary" aria-hidden="true" />
              <CardTitle>Streaming Genie + Live Tool Trace</CardTitle>
            </CardHeader>
            <CardContent className="text-sm text-muted-foreground">
              Watch every restaurant search, safety filter, and cart update happen in real time via
              SSE, with explicit confirmation before every order and browser approval above ₹2,000.
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <Truck className="mb-2 h-7 w-7 text-primary" aria-hidden="true" />
              <CardTitle>Deterministic ETA & Live Tracking</CardTitle>
            </CardHeader>
            <CardContent className="text-sm text-muted-foreground">
              Haversine-based estimated arrival times and a persistent order lifecycle tracker from
              PLACED to DELIVERED with instant cancellation while preparing.
            </CardContent>
          </Card>
        </div>
      </section>
    </div>
  );
}
