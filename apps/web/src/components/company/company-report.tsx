"use client";

import type { CalculationStatus, StatementScope } from "@finura/shared-types";
import { useParams, usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";

import { DocumentTable } from "@/components/documents/document-table";
import { ThirdPartyPanel } from "@/components/evidence/third-party-panel";
import { Loading } from "@/components/loading";
import { QueryError } from "@/components/query-error";
import { Card, CardContent } from "@/components/ui/card";
import { NativeSelect } from "@/components/ui/native-select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsPanel, TabsTab } from "@/components/ui/tabs";
import { preferredScope } from "@/lib/analysis";
import { formatDate, formatDateTime, formatDecimal, humanize } from "@/lib/format";
import { useCalculationStatus, useCompany, useDocuments, useFacts, usePrices } from "@/lib/queries";

import { RecalculateButton, RefreshPricesButton } from "./company-actions";
import { CompanyHeading, CompanySnapshot } from "./company-snapshot";
import { FactsTable } from "./facts-table";
import { MetricList } from "./metric-list";
import { PriceSummary } from "./price-summary";

const TABS = ["overview", "financials", "metrics", "prices", "evidence"] as const;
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
  const preferred = preferredScope({
    consolidated: consolidated.data?.fact_count ?? 0,
    unconsolidated: unconsolidated.data?.fact_count ?? 0,
  });
  return { statuses, preferred, query: consolidated.isError ? consolidated : unconsolidated };
}

function FinancialsPanel({ symbol, scope }: { symbol: string; scope: StatementScope }) {
  const facts = useFacts(symbol, scope);
  const documents = useDocuments(symbol);
  if (facts.isPending || documents.isPending) return <Loading label="Loading verified facts…" />;
  if (facts.isError) return <QueryError error={facts.error} />;
  if (documents.isError) return <QueryError error={documents.error} />;
  if (!facts.data.items.length) {
    return (
      <p className="text-sm text-muted-foreground">
        No {scope} facts have been verified yet. Facts appear here after their candidates are approved
        on the Documents and review page.
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-2">
      {facts.data.total > facts.data.items.length ? (
        <p className="text-xs text-muted-foreground">
          Showing {facts.data.items.length} of {facts.data.total} verified facts.
        </p>
      ) : null}
      <FactsTable facts={facts.data.items} documents={documents.data.items} />
    </div>
  );
}

function MetricsPanel({ symbol, scope, status }: { symbol: string; scope: StatementScope; status: CalculationStatus }) {
  const run = status.latest_run;
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <p className="text-sm text-muted-foreground">
          {run
            ? `Calculated ${formatDateTime(run.created_at)} from ${run.fact_count} verified facts ` +
              `(${run.calculation_version}).`
            : `No calculation has been run for ${scope} statements yet.`}
          {run && !status.latest_is_current ? " Verified facts have changed since." : null}
        </p>
        <RecalculateButton symbol={symbol} scope={scope} />
      </div>
      {run ? <MetricList run={run} /> : null}
    </div>
  );
}

const PRICE_TABLE_ROWS = 30;

function PricesPanel({ symbol }: { symbol: string }) {
  const prices = usePrices(symbol, 365);
  return (
    <div className="flex flex-col gap-4">
      <RefreshPricesButton symbol={symbol} />
      {prices.isPending ? <Loading label="Loading prices…" /> : null}
      {prices.isError ? <QueryError error={prices.error} /> : null}
      {prices.data ? (
        <>
          <PriceSummary data={prices.data} />
          <Table>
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
                  <TableCell className="text-muted-foreground">{p.is_final ? "Final" : "May be intraday"}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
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
    <div className="flex flex-col gap-6">
      <section className="flex flex-col gap-2">
        <h3 className="font-medium">Source documents</h3>
        {documents.isPending ? <Loading /> : null}
        {documents.isError ? <QueryError error={documents.error} /> : null}
        {documents.data ? <DocumentTable documents={documents.data.items} /> : null}
      </section>
      <ThirdPartyPanel symbol={symbol} />
      <section className="flex flex-col gap-1 text-sm">
        <h3 className="font-medium">Market data</h3>
        <p className="text-muted-foreground">
          {prices.data ? `${prices.data.attribution ?? prices.data.source} (${prices.data.source})` : "—"}
        </p>
      </section>
      {run ? (
        <section className="flex flex-col gap-1 text-sm">
          <h3 className="font-medium">Calculation run</h3>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-muted-foreground">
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
      <div className="flex flex-wrap items-start justify-between gap-4">
        <CompanyHeading company={company.data} />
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

      <Tabs value={tab} onValueChange={selectTab}>
        <TabsList>
          {TABS.map((t) => (
            <TabsTab key={t} value={t}>
              {humanize(t)}
            </TabsTab>
          ))}
        </TabsList>

        <TabsPanel value="overview">
          {statusQuery.isError ? <QueryError error={statusQuery.error} /> : null}
          {status ? (
            <Card>
              <CardContent>
                <CompanySnapshot
                  company={company.data}
                  scope={scope}
                  run={status.latest_run}
                  factCount={status.fact_count}
                  runIsCurrent={status.latest_is_current}
                />
              </CardContent>
            </Card>
          ) : statusQuery.isError ? null : (
            <Loading />
          )}
        </TabsPanel>
        <TabsPanel value="financials">
          <FinancialsPanel symbol={symbol} scope={scope} />
        </TabsPanel>
        <TabsPanel value="metrics">
          {statusQuery.isError ? <QueryError error={statusQuery.error} /> : null}
          {status ? <MetricsPanel symbol={symbol} scope={scope} status={status} /> : null}
        </TabsPanel>
        <TabsPanel value="prices">
          <PricesPanel symbol={symbol} />
        </TabsPanel>
        <TabsPanel value="evidence">
          <EvidencePanel symbol={symbol} status={status} />
        </TabsPanel>
      </Tabs>
    </div>
  );
}
