import { LoaderCircle } from "lucide-react";
import { cn } from "cn";

export function Loading({ label = "Loading…", className }: { label?: string; className?: string }) {
  return (
    <p
      role="status"
      className={cn("flex items-center gap-2 text-sm text-muted-foreground", className)}
    >
      <LoaderCircle className="size-4 animate-spin" aria-hidden />
      {label}
    </p>
  );
}
