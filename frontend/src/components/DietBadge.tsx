import { AlertTriangle, CheckCircle2, Flame, Leaf } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import type { VegType } from "@/types/api";

export function DietBadge({
  vegType,
  jainFriendly,
}: {
  vegType: VegType;
  jainFriendly?: boolean;
}) {
  if (jainFriendly) {
    return (
      <Badge variant="success" className="gap-1">
        <Leaf className="h-3 w-3" aria-hidden="true" />
        Jain Veg
      </Badge>
    );
  }
  if (vegType === "veg") {
    return (
      <Badge variant="success" className="gap-1">
        <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
        Veg
      </Badge>
    );
  }
  if (vegType === "egg") {
    return <Badge variant="warning">Egg</Badge>;
  }
  return <Badge variant="destructive">Non-Veg</Badge>;
}

export function SpiceBadge({ level }: { level: number }) {
  return (
    <Badge variant="outline" className="gap-1" aria-label={`Spice level ${level} out of 5`}>
      <Flame className="h-3 w-3 text-orange-500" aria-hidden="true" />
      Spice {level}/5
    </Badge>
  );
}

export function AllergenBadges({ allergens }: { allergens: string[] | null }) {
  if (allergens === null) {
    return (
      <Badge variant="warning" className="gap-1">
        <AlertTriangle className="h-3 w-3" aria-hidden="true" />
        Allergens Unknown (Unsafe)
      </Badge>
    );
  }
  if (allergens.length === 0) {
    return <Badge variant="outline">No declared allergens</Badge>;
  }
  return (
    <>
      {allergens.map((a) => (
        <Badge key={a} variant="warning">
          Contains: {a.replace("_", " ")}
        </Badge>
      ))}
    </>
  );
}
