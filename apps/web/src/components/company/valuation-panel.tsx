"use client";

import type {
  StatementScope,
  ValuationModelStatus,
  ValuationModelValue,
  ValuationRun,
  ValuationValue,
} from "@finura/shared-types";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Scale } from "lucide-react";
import { useState } from "react";

import { FigureLegend, FigureText } from "@/components/evidence/figure";
import { Loading } from "@/components/loading";
import { SectionHeader } from "@/components/page-header";
import { QueryError, errorMessage } from "@/components/query-error";
import { Stat, StatGrid } from "@/components/stat";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { apiPost } from "@/lib/api-client";
import { formatDate, formatDateTime, formatDecimal, formatMetric, formatPeriod, humanize } from "@/lib/format";
import { queryKeys, useValuation, useValuationModels } from "@/lib/queries";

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
    <div className="flex flex-col items-end gap-1">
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
    <FigureText provisional={value.provisional} className="font-medium">
      {formatMetric(value.value, value.unit, currency)}
    </FigureText>
  );
}

/** Whether a multiple rests on verified facts only, or on a third-party figure too. */
function Basis({ value }: { value: ValuationValue }) {
  if (value.status !== "computed" || value.value === null) return null;
  return value.provisional ? <Badge variant="warning">Third-party input</Badge> : <Badge variant="positive">Verified inputs</Badge>;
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
          <Badge variant="warning">third-party</Badge>
        </li>
      ))}
    </ul>
  );
}

/** A model's base case (primary free cash flow base) from the latest model run, as a summary figure. */
function BaseCase({ models, model, label }: { models: ValuationModelStatus | undefined; model: string; label: string }) {
  const run = models?.latest_run;
  const value: ValuationModelValue | undefined = run?.results.find(
    (r) => r.model === model && r.scenario === "base" && r.primary !== false,
  );
  if (!run || !value) return <Stat label={label} value="—" detail="No model run yet" />;
  if (value.status !== "computed" || value.value_per_share === null) {
    return <Stat label={label} value="Blocked" detail={value.reason ?? undefined} />;
  }
  return (
    <Stat
      label={`${label}, base case`}
      value={
        <FigureText provisional={value.provisional}>
          {run.currency} {formatDecimal(value.value_per_share, 2, 2)}
        </FigureText>
      }
      detail={
        value.difference_to_price !== null
          ? `${formatMetric(value.difference_to_price, "ratio", null)} against the price · an estimate`
          : "An estimate"
      }
    />
  );
}

function Summary({ run, current, models }: { run: ValuationRun; current: boolean; models: ValuationModelStatus | undefined }) {
  const modelsCurrent = models?.latest_run ? models.latest_is_current : true;
  return (
    <StatGrid>
      <Stat
        label="Price used"
        value={`${run.currency} ${formatDecimal(run.price, 2, 2)}`}
        detail={`Final close, ${formatDate(run.price_date)}`}
      />
      <BaseCase models={models} model="dcf" label="Discounted cash flow" />
      <BaseCase models={models} model="ddm" label="Dividend discount" />
      <Stat
        label="Status"
        value={
          current && modelsCurrent ? (
            <Badge variant="positive">Current</Badge>
          ) : (
            <Badge variant="warning">Out of date</Badge>
          )
        }
        detail={
          current && modelsCurrent
            ? "Price and inputs unchanged since the runs"
            : !current
              ? "Multiples: the price or inputs changed; value again"
              : "Models: inputs changed; run the models again"
        }
      />
    </StatGrid>
  );
}

const SECTIONS = [
  { id: "valuation-multiples", label: "Multiples" },
  { id: "valuation-models", label: "Intrinsic models" },
  { id: "valuation-assumptions", label: "Assumptions" },
];

/**
 * Valuation at the latest final price: a summary, the multiples from the
 * latest stored run, then the owner-assumption models (see ValuationModels).
 * Verified inputs, third-party figures, assumptions and calculated estimates
 * are told apart throughout. Select a row for its formula and inputs.
 */
export function ValuationPanel({ symbol, scope }: { symbol: string; scope: StatementScope }) {
  const status = useValuation(symbol, scope);
  const models = useValuationModels(symbol, scope);
  const [selected, setSelected] = useState<string | null>(null);
  const run = status.data?.latest_run;
  const chosen = run?.results.find((r) => r.key === selected);

  return (
    <div className="flex flex-col gap-8">
      <div className="flex flex-col gap-4">
        <SectionHeader
          title="Valuation"
          description={`${humanize(scope)} statements, at the latest final price. Values only; no buy, hold or sell view is implied.`}
          actions={<ValueButton symbol={symbol} scope={scope} />}
        />
        {run ? <Summary run={run} current={status.data?.latest_is_current ?? false} models={models.data} /> : null}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <nav aria-label="Valuation sections" className="flex flex-wrap gap-1 text-sm">
            {SECTIONS.map((s) => (
              <a
                key={s.id}
                href={`#${s.id}`}
                className="rounded-md px-2.5 py-1 text-muted-foreground hover:bg-muted hover:text-foreground"
              >
                {s.label}
              </a>
            ))}
          </nav>
          <FigureLegend
            verified="Verified input"
            provisional="Third-party input"
            assumption="Your assumption"
            estimate="Calculated estimate"
          />
        </div>
      </div>

      <section id="valuation-multiples" aria-label="Multiples" className="flex scroll-mt-6 flex-col gap-3">
        <SectionHeader as="h3" title="Multiples" description="Price against the latest verified financials" />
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
            <Table framed>
              <TableHeader>
                <TableRow>
                  <TableHead>Multiple</TableHead>
                  <TableHead>Financial inputs</TableHead>
                  <TableHead>Basis</TableHead>
                  <TableHead className="text-right">Value</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {run.results.map((r) => (
                  <TableRow key={r.key} data-state={selected === r.key ? "selected" : undefined}>
                    <TableCell>
                      <button
                        type="button"
                        onClick={() => setSelected(selected === r.key ? null : r.key)}
                        aria-pressed={selected === r.key}
                        title={r.reason ?? r.formula}
                        className="-mx-1 rounded px-1 text-left underline-offset-2 hover:underline focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none"
                      >
                        {r.name}
                      </button>
                    </TableCell>
                    <TableCell className="text-muted-foreground">
                      {r.period_end ? formatPeriod(r.period_type, r.period_end) : r.reason ? "" : "last 12 months"}
                    </TableCell>
                    <TableCell>
                      <Basis value={r} />
                    </TableCell>
                    <TableCell className="text-right tabular-nums">
                      <ValueText value={r} currency={run.currency} />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            <p className="text-xs text-muted-foreground">
              † Provisional: uses a third-party figure or third-party dividends. Shares in issue are share capital
              divided by the face value; total equity includes any non-controlling interest. Select a multiple for its
              formula and inputs.
            </p>
            {chosen ? (
              <section
                aria-label="Valuation details"
                className="flex flex-col gap-2 rounded-lg border border-info/20 bg-info-soft/50 p-4"
              >
                <h4 className="text-sm font-medium">{chosen.name}</h4>
                <MetricValueDetails value={chosen} />
                <Dividends value={chosen} />
              </section>
            ) : null}
          </>
        ) : null}
      </section>

      <ValuationModels symbol={symbol} scope={scope} />
    </div>
  );
}
