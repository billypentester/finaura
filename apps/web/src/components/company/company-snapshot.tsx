"use client";

import type { CalculationRun, Company, Frequency, MetricValue, StatementScope } from "@finura/shared-types";
import { TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { FigureLegend, FigureText, Unavailable } from "@/components/evidence/figure";
import { Loading } from "@/components/loading";
import { SectionHeader } from "@/components/page-header";
import { QueryError } from "@/components/query-error";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { NativeSelect } from "@/components/ui/native-select";
import { RATIO_GROUPS, computedPeriodEnds, metricsAt, ratioGroup } from "@/lib/analysis";
import { formatDate, formatMetric, formatPeriod, humanize } from "@/lib/format";
import { usePrices } from "@/lib/queries";

import { RecalculateButton, RefreshPricesButton } from "./company-actions";
import { FrequencyToggle } from "./frequency-toggle";
import { KeyFinancials } from "./key-financials";
import { MetricValueDetails } from "./metric-table";
import { PRICE_HISTORY_ROWS } from "./price-chart";
import { PriceSummary } from "./price-summary";

const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

/** The company's identity: name, symbol, sector and reporting basis. `as` sets the heading level. */
export function CompanyHeading({ company, as: Heading = "h2" }: { company: Company; as?: "h1" | "h2" }) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <div className="eyebrow">{company.sector.name}</div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="rounded-md border bg-card px-1.5 py-0.5 text-xs font-semibold tracking-wide">
          {company.symbol}
        </span>
        <Heading className={Heading === "h1" ? "font-editorial text-2xl leading-tight sm:text-[1.75rem]" : "font-editorial text-lg leading-snug"}>
          {company.name}
        </Heading>
      </div>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-muted-foreground">
        <span>Fiscal year ends {MONTHS[company.fiscal_year_end_month - 1]}</span>
        <span aria-hidden>·</span>
        <span>Reports in {company.reporting_currency}</span>
        <Badge variant={company.identity_status === "verified" ? "positive" : "outline"}>
          Identity {company.identity_status}
        </Badge>
        {company.listing_status !== "listed" ? (
          <Badge variant="destructive">{humanize(company.listing_status)}</Badge>
        ) : null}
      </div>
    </div>
  );
}

function MarketSection({ symbol }: { symbol: string }) {
  const prices = usePrices(symbol, PRICE_HISTORY_ROWS);
  if (prices.isPending) return <Loading label="Loading prices…" />;
  if (prices.isError) return <QueryError error={prices.error} title="Prices could not be loaded" />;
  return <PriceSummary data={prices.data} />;
}

function Gaps({
  factCount,
  run,
  runIsCurrent,
  symbol,
  scope,
}: {
  factCount: number;
  run: CalculationRun | null;
  runIsCurrent: boolean;
  symbol: string;
  scope: StatementScope;
}) {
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
        {run && !runIsCurrent ? (
          <div className="mt-2">
            <RecalculateButton symbol={symbol} scope={scope} />
          </div>
        ) : null}
      </AlertDescription>
    </Alert>
  );
}

function RatioValue({
  value,
  selected,
  onSelect,
}: {
  value: MetricValue | null;
  selected: boolean;
  onSelect: () => void;
}) {
  if (value?.value == null) return <Unavailable title="No computed value for this period" />;
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      title="Formula and inputs"
      className="-mx-1 rounded px-1 underline-offset-2 hover:underline focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none aria-pressed:bg-info-soft aria-pressed:ring-1 aria-pressed:ring-info/30"
    >
      <FigureText provisional={value.provisional}>{formatMetric(value.value, value.unit, value.currency)}</FigureText>
    </button>
  );
}

type RatioRow = ReturnType<typeof metricsAt>[number];

/** Ratios in reading groups (profitability, liquidity, leverage, growth, cash flow). */
function RatioGroups({ rows }: { rows: RatioRow[] }) {
  const [selected, setSelected] = useState<string | null>(null);
  const chosen = rows.find((r) => r.metric.metric_key === selected)?.value;
  const groups = [
    ...RATIO_GROUPS.map((g) => ({ ...g, rows: rows.filter((r) => ratioGroup(r.metric) === g.key) })),
    { key: "other", label: "Other", rows: rows.filter((r) => ratioGroup(r.metric) === null) },
  ].filter((g) => g.rows.length);
  return (
    <div className="flex flex-col gap-2">
    <div className="gap-4 md:columns-2 xl:columns-3">
      {groups.map((group) => (
        <section key={group.key} aria-label={group.label} className="mb-4 break-inside-avoid rounded-lg border bg-card">
          <h4 className="eyebrow border-b px-4 py-2.5">{group.label}</h4>
          <dl className="divide-y px-4">
            {group.rows.map(({ metric, value }) => (
              <div key={metric.metric_key} className="flex items-baseline justify-between gap-3 py-2">
                <dt className="flex min-w-0 flex-col">
                  <span className="text-sm">{metric.name}</span>
                  {value ? (
                    <span className="text-xs text-muted-foreground">{formatPeriod(value.period_type, value.period_end)}</span>
                  ) : null}
                </dt>
                <dd className="shrink-0 text-sm font-medium">
                  <RatioValue
                    value={value}
                    selected={selected === metric.metric_key}
                    onSelect={() => setSelected(selected === metric.metric_key ? null : metric.metric_key)}
                  />
                </dd>
              </div>
            ))}
          </dl>
        </section>
      ))}
    </div>
      {chosen ? (
        <section aria-label="Ratio details" className="flex flex-col gap-2 rounded-lg border border-info/20 bg-info-soft/50 p-4">
          <h4 className="text-sm font-medium">
            {chosen.name} · {formatPeriod(chosen.period_type, chosen.period_end)}
          </h4>
          <MetricValueDetails value={chosen} />
        </section>
      ) : null}
    </div>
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
  showHeading = true,
}: {
  company: Company;
  scope: StatementScope;
  run: CalculationRun | null;
  factCount: number;
  runIsCurrent: boolean;
  /** Off where the page already names the company. */
  showHeading?: boolean;
}) {
  const [frequency, setFrequency] = useState<Frequency>("annual");
  const [periodEnd, setPeriodEnd] = useState<string | null>(null);
  const values = run?.values ?? [];
  const periods = computedPeriodEnds(values);
  const rows = metricsAt(values, periodEnd);
  const reportHref = `/companies/${company.symbol}`;

  return (
    <div className="flex flex-col gap-8">
      {showHeading ? <CompanyHeading company={company} /> : null}

      <section className="flex flex-col gap-3" aria-label="Market">
        <SectionHeader as="h3" title="Market" actions={<RefreshPricesButton symbol={company.symbol} />} />
        <MarketSection symbol={company.symbol} />
      </section>

      <section className="flex flex-col gap-3" aria-label="Key financials">
        <SectionHeader
          as="h3"
          title="Key financials"
          description={`${humanize(scope)} statements · ${company.reporting_currency} millions`}
          actions={<FrequencyToggle value={frequency} onChange={setFrequency} />}
        />
        <KeyFinancials symbol={company.symbol} scope={scope} frequency={frequency} />
        <p className="text-xs">
          <Link href={`${reportHref}?tab=financials`} className="text-muted-foreground underline underline-offset-2 hover:text-foreground">
            Full statements, annual and quarterly
          </Link>
        </p>
      </section>

      <section className="flex flex-col gap-3" aria-label="Key ratios">
        <SectionHeader
          as="h3"
          title="Key ratios"
          description={`${humanize(scope)} statements · ${factCount} verified facts`}
          actions={
            periods.length ? (
              <label className="flex items-center gap-2 text-xs">
                <span className="text-muted-foreground">Period</span>
                <NativeSelect
                  value={periodEnd ?? ""}
                  onChange={(e) => setPeriodEnd(e.target.value || null)}
                  className="h-7 text-xs"
                >
                  <option value="">Latest available</option>
                  {periods.map((end) => (
                    <option key={end} value={end}>
                      {formatDate(end)}
                    </option>
                  ))}
                </NativeSelect>
              </label>
            ) : null
          }
        />
        {rows.some((r) => r.value) ? (
          <RatioGroups rows={rows} />
        ) : (
          <p className="text-sm text-muted-foreground">
            {periodEnd ? `No metric has a computed value for ${formatDate(periodEnd)}.` : "No metric has been computed yet."}
          </p>
        )}
        {run ? (
          <p className="text-xs text-muted-foreground">
            {run.computed_count} computed
            {run.provisional_count ? ` (${run.provisional_count} provisional †, using third-party figures)` : ""},{" "}
            {run.blocked_count} blocked ·{" "}
            <Link href={`${reportHref}?tab=metrics`} className="underline underline-offset-2 hover:text-foreground">
              formulas, sources and blocked reasons
            </Link>
          </p>
        ) : null}
      </section>

      <Gaps factCount={factCount} run={run} runIsCurrent={runIsCurrent} symbol={company.symbol} scope={scope} />

      <FigureLegend
        verified="Verified fact, or calculated only from verified facts"
        provisional="Provisional: a third-party figure stands in where no verified fact exists"
        unavailable="Not available for that period"
      />
    </div>
  );
}
