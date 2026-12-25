import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const alertVariants = cva(
  "relative w-full rounded-lg border p-4 text-sm leading-relaxed",
  {
    variants: {
      variant: {
        default: "border-border bg-background text-foreground",
        warning: "border-amber-300 bg-amber-50 text-amber-950",
        destructive: "border-red-300 bg-red-50 text-red-900",
        success: "border-emerald-300 bg-emerald-50 text-emerald-950",
      },
    },
    defaultVariants: {
      variant: "default",
    },
  }
);

export interface AlertProps
  extends React.HTMLAttributes<HTMLDivElement>,
    VariantProps<typeof alertVariants> {}

export function Alert({ className, variant, ...props }: AlertProps) {
  return <div role="alert" className={cn(alertVariants({ variant }), className)} {...props} />;
}
