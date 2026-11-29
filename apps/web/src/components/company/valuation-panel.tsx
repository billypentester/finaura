"use client";

import type { StatementScope, ValuationRun, ValuationValue } from "@finura/shared-types";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { cn } from "cn";
import { Scale } from "lucide-react";
import { useState } from "react";

import { Loading } from "@/components/loading";
import { QueryError, errorMessage } from "@/components/query-error";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { apiPost } from "@/lib/api-client";
import { formatDate, formatDateTime, formatDecimal, formatMetric, formatPeriod, humanize } from "@/lib/format";
import { queryKeys, useValuation } from "@/lib/queries";

import { MetricValueDetails } from "./metric-table";
import { ValuationModels } from "./valuation-models";

function ValueButton({ symbol, scope }: { symbol: string; scope: StatementScope }) {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: () =>
      apiPost<ValuationRun>(`/companies/${encodeURIComponent(symbol)}/valuation-runs`, {
        params: { scope },
        timeoutMs: 60_000,
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.valuation(symbol, scope) }),
  });
  return (
    <div className="flex flex-col items-start gap-1">
      <Button variant="outline" size="sm" onClick={() => mutation.mutate()} disabled={mutation.isPending}>
        <Scale data-icon="inline-start" />
        {mutation.isPending ? "Valuing…" : "Value at the latest price"}
      </Button>
      {mutation.isError ? (
        <p role="alert" className="text-xs text-destructive">
          {errorMessage(mutation.error)}
        </p>
      ) : null}
    </div>
  );
}

function ValueText({ value, currency }: { value: ValuationValue; currency: string }) {
  if (value.status !== "computed" || value.value === null) {
    return <span className="text-xs text-muted-foreground">blocked</span>;
  }
  return (
    <span className={cn(value.provisional && "text-muted-foreground italic")}>
      {formatMetric(value.value, value.unit, currency)}
      {value.provisional ? <sup aria-label="provisional, third-party">†</sup> : null}
    </span>
  );
}

function Dividends({ value }: { value: ValuationValue }) {
  if (!value.dividends.length) return null;
  return (
    <ul className="flex flex-col gap-1 text-sm">
      {value.dividends.map((d) => (
        <li key={d.event_id} className="flex flex-wrap items-baseline gap-x-3">
          <span className="font-medium">Dividend per share</span>
          <span className="tabular-nums">{formatDecimal(d.dividend_per_share, 4, 2)}</span>
          <span className="text-muted-foreground">ex-date {formatDate(d.ex_date)}</span>
          <span className="text-muted-foreground italic">third-party</span>
        </li>
      ))}
    </ul>
  );
}

/**
 * Valuation multiples at the latest final price, from the latest stored run,
 * then the owner-assumption models (see ValuationModels).
 * Provisional values (a third-party figure or dividend among the inputs) are
 * italic and marked †. Select a row for its formula and inputs.
 */
export function ValuationPanel({ symbol, scope }: { symbol: string; scope: StatementScope }) {
  const status = useValuation(symbol, scope);
  const [selected, setSelected] = useState<string | null>(null);
  const run = status.data?.latest_run;
  const chosen = run?.results.find((r) => r.key === selected);

  return (
    <div className="flex flex-col gap-4">
      <ValueButton symbol={symbol} scope={scope} />
      {status.isPending ? <Loading label="Loading valuation…" /> : null}
      {status.isError ? <QueryError error={status.error} /> : null}
      {status.data && !run ? (
        <p className="text-sm text-muted-foreground">No valuation has been run for {humanize(scope)} statements yet.</p>
      ) : null}
      {run ? (
        <>
          <p className="text-sm text-muted-foreground">
            At {run.currency} {formatDecimal(run.price, 2, 2)}, the final price on {formatDate(run.price_date)}.{" "}
            {run.computed_count} computed
            {run.provisional_count ? ` (${run.provisional_count} provisional)` : ""}, {run.blocked_count} blocked ·{" "}
            {run.valuation_version}, {formatDateTime(run.created_at)}
            {status.data?.latest_is_current ? "" : " · out of date: the price or inputs have changed since"}
          </p>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Multiple</TableHead>
                <TableHead>Financial inputs</TableHead>
                <TableHead className="text-right">Value</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {run.results.map((r) => (
                <TableRow key={r.key}>
                  <TableCell>
                    <button
                      type="button"
                      onClick={() => setSelected(selected === r.key ? null : r.key)}
                      aria-pressed={selected === r.key}
                      title={r.reason ?? r.formula}
                      className="rounded px-1 text-left underline-offset-2 hover:underline aria-pressed:bg-muted"
                    >
                      {r.name}
                    </button>
                  </TableCell>
                  <TableCell className="text-muted-foreground">
                    {r.period_end ? formatPeriod(r.period_type, r.period_end) : r.reason ? "" : "last 12 months"}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    <ValueText value={r} currency={run.currency} />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          <p className="text-xs text-muted-foreground">
            † Provisional: uses a third-party figure or third-party dividends. Shares in issue are share capital divided
            by the face value; total equity includes any non-controlling interest. No buy, hold or sell view is implied.
          </p>
          {chosen ? (
            <section aria-label="Valuation details" className="flex flex-col gap-2 rounded-lg border bg-muted/30 p-3">
              <h4 className="text-sm font-medium">{chosen.name}</h4>
              <MetricValueDetails value={chosen} />
              <Dividends value={chosen} />
            </section>
          ) : null}
        </>
      ) : null}
      <ValuationModels symbol={symbol} scope={scope} />
    </div>
  );
}
