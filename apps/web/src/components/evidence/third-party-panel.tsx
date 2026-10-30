"use client";

import type { Observation, ObservationRefresh } from "@finura/shared-types";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";

import { Loading } from "@/components/loading";
import { QueryError, errorMessage } from "@/components/query-error";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { apiPost } from "@/lib/api-client";
import { formatDateTime, formatDecimal, formatMoney, humanize } from "@/lib/format";
import { useHasRole, useObservations } from "@/lib/queries";

import { SOURCE_NAMES, sourceName } from "./external-checks";

const HEADLINE = ["revenue", "profit_after_tax", "eps_basic", "total_assets", "total_equity"];

function RefreshButton({ symbol, source }: { symbol: string; source: string }) {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: () =>
      apiPost<ObservationRefresh>(`/companies/${encodeURIComponent(symbol)}/observations/refresh`, {
        params: { source },
        timeoutMs: 120_000,
      }),
    // New observations change the checks shown on candidates and facts too.
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["company", symbol] }),
  });
  return (
    <div className="flex flex-col items-start gap-1">
      <Button variant="outline" size="sm" onClick={() => mutation.mutate()} disabled={mutation.isPending}>
        <RefreshCw data-icon="inline-start" className={mutation.isPending ? "animate-spin" : undefined} />
        {mutation.isPending ? "Fetching…" : `Refresh ${sourceName(source)}`}
      </Button>
      {mutation.isError ? (
        <p role="alert" className="text-xs text-destructive">
          {errorMessage(mutation.error)}
        </p>
      ) : null}
      {mutation.isSuccess ? (
        <p role="status" className="text-xs text-muted-foreground">
          {mutation.data.received} values ({mutation.data.mapped} mapped): {mutation.data.inserted} new,{" "}
          {mutation.data.updated} changed
        </p>
      ) : null}
    </div>
  );
}

function SourceSummary({ source, items }: { source: string; items: Observation[] }) {
  const mapped = items.filter((o) => o.concept);
  const latest = mapped[0];
  const headline = latest
    ? HEADLINE.flatMap((concept) => {
        // Most recent period that has this item.
        const found = mapped.find((o) => o.concept === concept);
        return found ? [found] : [];
      })
    : [];
  return (
    <section className="flex flex-col gap-2">
      <h4 className="font-medium">{sourceName(source)}</h4>
      <p className="text-xs text-muted-foreground">
        {items.length} values, {mapped.length} mapped to Finura concepts
        {latest ? ` · retrieved ${formatDateTime(latest.retrieved_at)}` : ""}
      </p>
      {headline.length ? (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Item</TableHead>
              <TableHead>Period</TableHead>
              <TableHead className="text-right">Value</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {headline.map((o) => (
              <TableRow key={`${o.source_field}-${o.period_end}`}>
                <TableCell>{humanize(o.concept ?? o.source_label)}</TableCell>
                <TableCell>{o.fiscal_label}</TableCell>
                <TableCell className="text-right tabular-nums">
                  {o.unit === "monetary_per_share" ? formatDecimal(o.value, 2, 2) : formatMoney(o.value, o.currency)}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      ) : null}
    </section>
  );
}

/** Third-party figures held for the company: corroboration, never a replacement for its reports. */
export function ThirdPartyPanel({ symbol }: { symbol: string }) {
  const observations = useObservations(symbol);
  const canIngest = useHasRole("ingest");
  const sources = Object.keys(SOURCE_NAMES);
  return (
    <section className="flex flex-col gap-3">
      <h3 className="font-medium">Third-party data</h3>
      <p className="text-sm text-muted-foreground">
        Figures from data vendors, used to cross-check values read from the company&apos;s own reports.
        Vendors round figures and may group or restate items differently.
      </p>
      {canIngest ? (
        <div className="flex flex-wrap gap-3">
          {sources.map((source) => (
            <RefreshButton key={source} symbol={symbol} source={source} />
          ))}
        </div>
      ) : null}
      {observations.isPending ? <Loading /> : null}
      {observations.isError ? <QueryError error={observations.error} /> : null}
      {observations.data ? (
        observations.data.items.length ? (
          <div className="grid gap-6 lg:grid-cols-2">
            {sources.map((source) => {
              const items = observations.data.items.filter((o) => o.source === source);
              return items.length ? <SourceSummary key={source} source={source} items={items} /> : null;
            })}
          </div>
        ) : (
          <p className="text-sm text-muted-foreground">No third-party data has been fetched yet.</p>
        )
      ) : null}
    </section>
  );
}
