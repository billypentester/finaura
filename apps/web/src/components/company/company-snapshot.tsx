"use client";

import type { CalculationRun, Company, StatementScope } from "@finura/shared-types";
import { cn } from "cn";
import { TriangleAlert } from "lucide-react";
import Link from "next/link";

import { Loading } from "@/components/loading";
import { QueryError } from "@/components/query-error";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { headlineMetrics } from "@/lib/analysis";
import { formatMetric, formatPeriod, humanize } from "@/lib/format";
import { usePrices } from "@/lib/queries";

import { KeyFinancials } from "./key-financials";
import { PriceSummary } from "./price-summary";

const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];
const PRICE_HISTORY_DAYS = 90;

export function CompanyHeading({ company }: { company: Company }) {
  return (
    <div className="flex flex-col gap-1">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-sm">{company.symbol}</span>
        <span className="font-semibold">{company.name}</span>
        <Badge variant={company.identity_status === "verified" ? "secondary" : "outline"}>
          Identity {company.identity_status}
        </Badge>
        {company.listing_status !== "listed" ? (
          <Badge variant="destructive">{humanize(company.listing_status)}</Badge>
        ) : null}
      </div>
      <p className="text-sm text-muted-foreground">
        {company.sector.name} · Fiscal year ends {MONTHS[company.fiscal_year_end_month - 1]} · Reports in{" "}
        {company.reporting_currency}
      </p>
    </div>
  );
}

function MarketSection({ symbol }: { symbol: string }) {
  const prices = usePrices(symbol, PRICE_HISTORY_DAYS);
  if (prices.isPending) return <Loading label="Loading prices…" />;
  if (prices.isError) return <QueryError error={prices.error} title="Prices could not be loaded" />;
  return <PriceSummary data={prices.data} />;
}

function Gaps({ factCount, run, runIsCurrent }: { factCount: number; run: CalculationRun | null; runIsCurrent: boolean }) {
  const gaps: string[] = [];
  if (factCount === 0) {
    gaps.push("No financial facts have been verified in this scope yet, so no metric can be calculated.");
  } else if (run && run.blocked_count > run.computed_count) {
    gaps.push(
      `${run.blocked_count} of ${run.values.length} metric values are blocked, mostly because the ` +
        "statements they need have not been reviewed yet.",
    );
  }
  if (run && !runIsCurrent) gaps.push("Verified facts changed after this calculation. Recalculate to update it.");
  if (!gaps.length) return null;
  return (
    <Alert variant="warning">
      <TriangleAlert />
      <AlertTitle>Incomplete evidence</AlertTitle>
      <AlertDescription>
        <ul className="list-disc pl-4">
          {gaps.map((gap) => (
            <li key={gap}>{gap}</li>
          ))}
        </ul>
      </AlertDescription>
    </Alert>
  );
}

/**
 * What Finura knows about a company now: market price, the metrics computed
 * from verified facts, and what is missing. Every number comes from the API;
 * nothing is estimated here.
 */
export function CompanySnapshot({
  company,
  scope,
  run,
  factCount,
  runIsCurrent,
}: {
  company: Company;
  scope: StatementScope;
  run: CalculationRun | null;
  factCount: number;
  runIsCurrent: boolean;
}) {
  const headline = run ? headlineMetrics(run.values) : [];
  const reportHref = `/companies/${company.symbol}`;
  return (
    <div className="flex flex-col gap-5">
      <CompanyHeading company={company} />

      <section className="flex flex-col gap-2">
        <h3 className="text-sm font-medium">Market price</h3>
        <MarketSection symbol={company.symbol} />
      </section>

      <section className="flex flex-col gap-2">
        <h3 className="text-sm font-medium">
          Key financials{" "}
          <span className="font-normal text-muted-foreground">· annual · {humanize(scope)} statements</span>
        </h3>
        <KeyFinancials symbol={company.symbol} scope={scope} />
        <p className="text-xs text-muted-foreground">
          <Link href={`${reportHref}?tab=financials`} className="underline underline-offset-2">
            Full statements, annual and quarterly
          </Link>
        </p>
      </section>

      <section className="flex flex-col gap-2">
        <h3 className="text-sm font-medium">
          Key ratios{" "}
          <span className="font-normal text-muted-foreground">
            · {humanize(scope)} statements · {factCount} verified facts
          </span>
        </h3>
        {headline.length ? (
          <dl className="grid grid-cols-1 gap-x-6 gap-y-2 sm:grid-cols-2">
            {headline.map((m) => (
              <div key={m.metric_key} className="flex items-baseline justify-between gap-3 border-b pb-1">
                <dt className="flex flex-col">
                  <span>{m.name}</span>
                  <span className="text-xs text-muted-foreground">{formatPeriod(m.period_type, m.period_end)}</span>
                </dt>
                <dd className={cn("tabular-nums", m.provisional && "text-muted-foreground italic")}>
                  {m.value !== null ? formatMetric(m.value, m.unit, m.currency) : "—"}
                  {m.provisional ? <sup aria-label="provisional, third-party">†</sup> : null}
                </dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className="text-sm text-muted-foreground">No metric has been computed yet.</p>
        )}
        {run ? (
          <p className="text-xs text-muted-foreground">
            {run.computed_count} computed
            {run.provisional_count ? ` (${run.provisional_count} provisional †, using third-party figures)` : ""},{" "}
            {run.blocked_count} blocked ·{" "}
            <Link href={`${reportHref}?tab=metrics`} className="underline underline-offset-2">
              formulas, sources and blocked reasons
            </Link>
          </p>
        ) : null}
      </section>

      <Gaps factCount={factCount} run={run} runIsCurrent={runIsCurrent} />

      <p className="text-xs text-muted-foreground">
        Valuation multiples are on the Valuation tab; discounted cash flow, dividend analysis and written
        commentary are not available yet. Figures above are
        verified facts and deterministic calculations; values marked † are provisional, using a third-party
        figure where no verified fact exists.
      </p>
    </div>
  );
}
