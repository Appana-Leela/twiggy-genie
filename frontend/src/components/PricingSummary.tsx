import type { PricingBreakdown } from "@/types/api";

export function PricingSummary({ pricing }: { pricing: PricingBreakdown }) {
  return (
    <dl className="space-y-2 text-sm">
      <div className="flex justify-between">
        <dt className="text-muted-foreground">Subtotal</dt>
        <dd className="font-medium">₹{pricing.subtotal}</dd>
      </div>
      <div className="flex justify-between">
        <dt className="text-muted-foreground">Delivery Fee</dt>
        <dd className="font-medium">₹{pricing.delivery_fee}</dd>
      </div>
      <div className="flex justify-between">
        <dt className="text-muted-foreground">Platform Fee</dt>
        <dd className="font-medium">₹{pricing.platform_fee}</dd>
      </div>
      <div className="flex justify-between">
        <dt className="text-muted-foreground">Tax</dt>
        <dd className="font-medium">₹{pricing.tax}</dd>
      </div>
      <div className="flex justify-between border-t pt-2 text-base font-bold">
        <dt>Total Payable ({pricing.currency})</dt>
        <dd>₹{pricing.total}</dd>
      </div>
      <p className="text-xs text-muted-foreground">{pricing.policy_note}</p>
    </dl>
  );
}
