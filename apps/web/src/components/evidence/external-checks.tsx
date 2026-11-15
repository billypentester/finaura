import type { CheckStatus, ExternalCheck } from "@finura/shared-types";

import { Badge } from "@/components/ui/badge";
import { formatDate, formatDecimal, formatMoney } from "@/lib/format";

export const SOURCE_NAMES: Record<string, string> = {
  tickeranalysts: "Ticker Analysts",
  psxterminal: "PSX Terminal",
  scstrade: "SCS Trade",
};

const STATUS: Record<CheckStatus, { symbol: string; label: string; variant: "secondary" | "outline" | "destructive" }> = {
  agrees: { symbol: "✓", label: "agrees", variant: "secondary" },
  differs: { symbol: "≠", label: "differs", variant: "destructive" },
  other_scope: { symbol: "~", label: "matches the other scope", variant: "outline" },
};

export function sourceName(code: string): string {
  return SOURCE_NAMES[code] ?? code;
}

/** Amounts with sub-rupee precision are per-share figures; the rest are rupees. */
function formatAmount(value: string, precision: string): string {
  return Number(precision) < 1 ? formatDecimal(value, 2, 2) : formatMoney(value, "PKR");
}

/** One badge per third-party source: ✓ agrees, ≠ differs, ~ other scope. */
export function ExternalCheckBadges({ checks }: { checks: ExternalCheck[] }) {
  const bySource = new Map<string, ExternalCheck>();
  for (const check of checks) {
    // A source that differs on any of its fields is shown as differing.
    const seen = bySource.get(check.source);
    if (!seen || check.status === "differs") bySource.set(check.source, check);
  }
  return (
    <>
      {[...bySource.values()].map((check) => (
        <Badge
          key={check.source}
          variant={STATUS[check.status].variant}
          title={`${sourceName(check.source)} ${STATUS[check.status].label}`}
        >
          {STATUS[check.status].symbol} {sourceName(check.source)}
        </Badge>
      ))}
    </>
  );
}

/** What each third-party source reports for the same item and period. */
export function ExternalCheckList({ checks }: { checks: ExternalCheck[] }) {
  if (!checks.length) {
    return <p className="text-muted-foreground">No third-party source reports this item and period.</p>;
  }
  return (
    <ul className="flex flex-col gap-1.5">
      {checks.map((check) => (
        <li key={`${check.source}-${check.label}`} className="flex flex-col gap-0.5">
          <span className="flex flex-wrap items-baseline gap-x-2">
            <Badge variant={STATUS[check.status].variant}>
              {STATUS[check.status].symbol} {STATUS[check.status].label}
            </Badge>
            <a href={check.source_url} target="_blank" rel="noreferrer" className="underline underline-offset-2">
              {sourceName(check.source)}
            </a>
            <span className="text-muted-foreground">
              {check.label}, {check.fiscal_label}:
            </span>
            <span className="tabular-nums">{formatAmount(check.value, check.precision)}</span>
            {check.status === "differs" ? (
              <span className="text-muted-foreground tabular-nums">
                (ours − theirs: {formatAmount(check.difference, check.precision)})
              </span>
            ) : null}
          </span>
          {check.note ? <span className="text-xs text-muted-foreground">{check.note}</span> : null}
          <span className="text-xs text-muted-foreground">
            Rounded to {formatAmount(check.precision, check.precision)} · retrieved {formatDate(check.retrieved_at)}
          </span>
        </li>
      ))}
    </ul>
  );
}
