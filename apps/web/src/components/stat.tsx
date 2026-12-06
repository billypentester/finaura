import { cn } from "cn";
import type { ReactNode } from "react";

/** A row of summary figures that wraps to two columns on phones. */
export function StatGrid({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={cn("overflow-hidden rounded-lg border bg-card", className)}>
      {/* Cells draw their top and left borders; the offset hides the outer ones. */}
      <dl className="-mt-px -ml-px grid grid-cols-2 lg:auto-cols-fr lg:grid-flow-col lg:grid-cols-none">{children}</dl>
    </div>
  );
}

/** One labelled figure: the value as the API sent it (already formatted), and what it refers to. */
export function Stat({
  label,
  value,
  detail,
  className,
}: {
  label: ReactNode;
  value: ReactNode;
  detail?: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("flex min-w-0 flex-col gap-1 border-t border-l px-4 py-3", className)}>
      <dt className="eyebrow truncate">{label}</dt>
      <dd className="truncate text-lg font-semibold tracking-tight tabular-nums">{value}</dd>
      {detail ? <dd className="text-xs text-muted-foreground">{detail}</dd> : null}
    </div>
  );
}
