"use client";

import type { CalculationStatus, Frequency, StatementKind, StatementScope } from "@finura/shared-types";
import { MessageSquareText } from "lucide-react";
import Link from "next/link";
import { useParams, usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";

import { DocumentTable } from "@/components/documents/document-table";
import { ThirdPartyPanel } from "@/components/evidence/third-party-panel";
import { Loading } from "@/components/loading";
import { QueryError } from "@/components/query-error";
import { SectionHeader } from "@/components/page-header";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { NativeSelect } from "@/components/ui/native-select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsPanel, TabsTab } from "@/components/ui/tabs";
import { preferredScope } from "@/lib/analysis";
import { formatDate, formatDateTime, formatDecimal, humanize } from "@/lib/format";
import {
  useCalculationStatus,
  useCompany,
  useDocuments,
  useMetricTable,
  usePrices,
  useStatement,
} from "@/lib/queries";

import { RecalculateButton, RefreshPricesButton } from "./company-actions";
import { CompanyHeading, CompanySnapshot } from "./company-snapshot";
import { PRICE_HISTORY_ROWS } from "./price-chart";
import { DividendsPanel } from "./dividends-panel";
import { FrequencyToggle } from "./frequency-toggle";
import { MetricTable } from "./metric-table";
import { PriceSummary } from "./price-summary";
import { PsxReports } from "./psx-reports";
import { StatementTable } from "./statement-table";
import { ValuationPanel } from "./valuation-panel";

const TABS = ["overview", "financials", "metrics", "valuation", "prices", "dividends", "evidence"] as const;
type Tab = (typeof TABS)[number];
const SCOPES: StatementScope[] = ["consolidated", "unconsolidated"];

function isTab(value: string | null): value is Tab {
  return TABS.some((t) => t === value);
}

/** Both scopes' calculation status, and the scope to show by default. */
function useScopes(symbol: string) {
  const consolidated = useCalculationStatus(symbol, "consolidated");
  const unconsolidated = useCalculationStatus(symbol, "unconsolidated");
  const statuses: Partial<Record<StatementScope, CalculationStatus>> = {
    consolidated: consolidated.data,
    unconsolidated: unconsolidated.data,
  };
  const preferred = preferredScope(statuses);
  return { statuses, preferred, query: consolidated.isError ? consolidated : unconsolidated };
}

const STATEMENTS: { value: StatementKind; label: string }[] = [
  { value: "income_statement", label: "Income statement" },
  { value: "balance_sheet", label: "Balance sheet" },
  { value: "cash_flow", label: "Cash flow" },
];

function FinancialsPanel({
  symbol,
  scope,
  frequency,
  onFrequencyChange,
}: {
  symbol: string;
  scope: StatementScope;
  frequency: Frequency;
  onFrequencyChange: (value: Frequency) => void;
}) {
  const [kind, setKind] = useState<StatementKind>("income_statement");
  const statement = useStatement(symbol, kind, scope, frequency);
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Tabs value={kind} onValueChange={(value) => setKind(STATEMENTS.find((s) => s.value === value)?.value ?? kind)}>
          <TabsList>
            {STATEMENTS.map((s) => (
              <TabsTab key={s.value} value={s.value}>
                {s.label}
              </TabsTab>
            ))}
          </TabsList>
        </Tabs>
        <FrequencyToggle value={frequency} onChange={onFrequencyChange} />
      </div>
      {statement.isPending ? <Loading label="Loading statement…" /> : null}
      {statement.isError ? <QueryError error={statement.error} /> : null}
      {statement.data ? <StatementTable statement={statement.data} /> : null}
      {kind === "cash_flow" && frequency === "quarterly" ? (
        <p className="text-xs text-muted-foreground">
          Interim cash flows are reported year to date (3M, 6M, 9M), as companies publish them.
        </p>
      ) : null}
    </div>
  );
}

function MetricsPanel({
  symbol,
  scope,
  frequency,
  onFrequencyChange,
}: {
  symbol: string;
  scope: StatementScope;
  frequency: Frequency;
  onFrequencyChange: (value: Frequency) => void;
}) {
  const table = useMetricTable(symbol, scope, frequency);
  const run = table.data?.latest_run;
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        {table.data ? (
          <p className="text-sm text-muted-foreground">
            {run
              ? `Calculated ${formatDateTime(run.created_at)} from ${run.fact_count} verified facts ` +
                `(${run.calculation_version}).`
              : `No calculation has been run for ${scope} statements yet.`}
            {run && !table.data.latest_is_current ? " Verified facts have changed since." : null}
          </p>
        ) : (
          <span />
        )}
        <div className="flex flex-wrap items-start gap-3">
          <FrequencyToggle value={frequency} onChange={onFrequencyChange} />
          <RecalculateButton symbol={symbol} scope={scope} />
        </div>
      </div>
      {table.isPending ? <Loading label="Loading metrics…" /> : null}
      {table.isError ? <QueryError error={table.error} /> : null}
      {table.data ? <MetricTable table={table.data} /> : null}
    </div>
  );
}

const PRICE_TABLE_ROWS = 30;

function PricesPanel({ symbol }: { symbol: string }) {
  const prices = usePrices(symbol, PRICE_HISTORY_ROWS);
  return (
    <div className="flex flex-col gap-6">
      <SectionHeader title="Prices" description="Daily closes stored by Finura" actions={<RefreshPricesButton symbol={symbol} />} />
      {prices.isPending ? <Loading label="Loading prices…" /> : null}
      {prices.isError ? <QueryError error={prices.error} /> : null}
      {prices.data ? (
        <>
          <PriceSummary data={prices.data} />
          <section aria-label="Recent sessions" className="flex flex-col gap-3">
            <SectionHeader as="h3" title="Recent sessions" description={`The latest ${PRICE_TABLE_ROWS} stored days`} />
            <Table framed>
                <TableHeader>
                  <TableRow>
                    <TableHead>Date</TableHead>
                    <TableHead className="text-right">Close</TableHead>
                    <TableHead className="text-right">Volume</TableHead>
                    <TableHead>Status</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {prices.data.items.slice(0, PRICE_TABLE_ROWS).map((p) => (
                    <TableRow key={p.trade_date}>
                      <TableCell>{formatDate(p.trade_date)}</TableCell>
                      <TableCell className="text-right tabular-nums">{formatDecimal(p.price, 2, 2)}</TableCell>
                      <TableCell className="text-right tabular-nums">
                        {p.volume === null ? "—" : formatDecimal(String(p.volume), 0)}
                      </TableCell>
                      <TableCell>
                        {p.is_final ? (
                          <Badge variant="muted">Final</Badge>
                        ) : (
                          <Badge variant="warning">May be intraday</Badge>
                        )}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
          </section>
        </>
      ) : null}
    </div>
  );
}

function EvidencePanel({ symbol, status }: { symbol: string; status: CalculationStatus | undefined }) {
  const documents = useDocuments(symbol);
  const prices = usePrices(symbol, 1);
  const run = status?.latest_run;
  return (
    <div className="flex flex-col gap-10">
      <section className="flex flex-col gap-3">
        <SectionHeader title="Source documents" description="Reports registered for this company, newest first" />
        {documents.isPending ? <Loading /> : null}
        {documents.isError ? <QueryError error={documents.error} /> : null}
        {documents.data ? <DocumentTable documents={documents.data.items} /> : null}
      </section>
      <PsxReports symbol={symbol} />
      <ThirdPartyPanel symbol={symbol} />
      <section className="flex flex-col gap-2 text-sm">
        <SectionHeader title="Market data" />
        <p className="text-muted-foreground">
          {prices.data ? `${prices.data.attribution ?? prices.data.source} (${prices.data.source})` : "—"}
        </p>
      </section>
      {run ? (
        <section className="flex flex-col gap-2 text-sm">
          <SectionHeader title="Calculation run" />
          <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 rounded-lg border bg-card p-4 [&_dt]:text-muted-foreground">
            <dt>Version</dt>
            <dd>{run.calculation_version}</dd>
            <dt>Input fingerprint</dt>
            <dd className="font-mono text-xs break-all">{run.input_fingerprint}</dd>
            <dt>Run by</dt>
            <dd>
              {run.created_by}, {formatDateTime(run.created_at)}
            </dd>
          </dl>
        </section>
      ) : null}
    </div>
  );
}

export function CompanyReport() {
  const symbol = useParams<{ symbol: string }>().symbol.toUpperCase();
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const requested = searchParams.get("tab");
  const tab: Tab = isTab(requested) ? requested : "overview";
  const [chosenScope, setChosenScope] = useState<StatementScope | null>(null);
  const [frequency, setFrequency] = useState<Frequency>("annual");

  const company = useCompany(symbol);
  const { statuses, preferred, query: statusQuery } = useScopes(symbol);
  const scope = chosenScope ?? preferred;
  const status = statuses[scope];

  if (company.isPending) return <Loading label={`Loading ${symbol}…`} />;
  if (company.isError) return <QueryError error={company.error} title={`${symbol} could not be loaded`} />;

  function selectTab(value: unknown) {
    if (!isTab(typeof value === "string" ? value : null)) return;
    const params = new URLSearchParams(searchParams);
    params.set("tab", String(value));
    router.replace(`${pathname}?${params.toString()}`, { scroll: false });
  }

  return (
    <div className="flex flex-col gap-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <CompanyHeading company={company.data} as="h1" />
        <div className="flex flex-wrap items-center gap-3">
        <Link
          href={`/?company=${encodeURIComponent(symbol)}`}
          className={buttonVariants({ variant: "outline", size: "sm" })}
        >
          <MessageSquareText data-icon="inline-start" />
          Ask the analyst
        </Link>
        <label className="flex items-center gap-2 text-sm">
          <span className="text-muted-foreground">Statements</span>
          <NativeSelect value={scope} onChange={(e) => setChosenScope(SCOPES.find((s) => s === e.target.value) ?? null)}>
            {SCOPES.map((s) => (
              <option key={s} value={s}>
                {humanize(s)} ({statuses[s]?.fact_count ?? "…"} facts)
              </option>
            ))}
          </NativeSelect>
        </label>
        </div>
      </header>

      <Tabs value={tab} onValueChange={selectTab} className="gap-6">
        <TabsList variant="line" aria-label="Company report sections">
          {TABS.map((t) => (
            <TabsTab key={t} value={t}>
              {humanize(t)}
            </TabsTab>
          ))}
        </TabsList>

        <TabsPanel value="overview">
          {statusQuery.isError ? <QueryError error={statusQuery.error} /> : null}
          {status ? (
            <CompanySnapshot
              company={company.data}
              scope={scope}
              run={status.latest_run}
              factCount={status.fact_count}
              runIsCurrent={status.latest_is_current}
              showHeading={false}
            />
          ) : statusQuery.isError ? null : (
            <Loading />
          )}
        </TabsPanel>
        <TabsPanel value="financials">
          <FinancialsPanel symbol={symbol} scope={scope} frequency={frequency} onFrequencyChange={setFrequency} />
        </TabsPanel>
        <TabsPanel value="metrics">
          <MetricsPanel symbol={symbol} scope={scope} frequency={frequency} onFrequencyChange={setFrequency} />
        </TabsPanel>
        <TabsPanel value="valuation">
          <ValuationPanel symbol={symbol} scope={scope} />
        </TabsPanel>
        <TabsPanel value="prices">
          <PricesPanel symbol={symbol} />
        </TabsPanel>
        <TabsPanel value="dividends">
          <DividendsPanel symbol={symbol} scope={scope} />
        </TabsPanel>
        <TabsPanel value="evidence">
          <EvidencePanel symbol={symbol} status={status} />
        </TabsPanel>
      </Tabs>
    </div>
  );
}
