"use client";

import type {
  ScenarioAssumptions,
  StatementScope,
  ValuationModelRun,
  ValuationModelDefaults,
  ValuationModelRunCreate,
  ValuationModelStatus,
  ValuationScenario,
} from "@finura/shared-types";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { cn } from "cn";
import { Calculator } from "lucide-react";
import { type FormEvent, useState } from "react";

import { ASSUMPTION } from "@/components/evidence/figure";
import { Loading } from "@/components/loading";
import { SectionHeader } from "@/components/page-header";
import { QueryError, errorMessage } from "@/components/query-error";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { apiGet, apiPost } from "@/lib/api-client";
import { formatDate, formatDateTime, formatDecimal, formatMetric, formatPeriod, shiftDecimal } from "@/lib/format";
import { queryKeys, useValuationModels } from "@/lib/queries";

import { DcfBases } from "./dcf-bases";
import { MetricValueDetails } from "./metric-table";
import { Breakdown, PerShare, SCENARIO_NAMES, SCENARIOS, SensitivityTable } from "./valuation-model-parts";

type Field = keyof ScenarioAssumptions;
type Percentages = Record<Field, string>;

const FIELDS: { key: Field; label: string }[] = [
  { key: "cost_of_equity", label: "Cost of equity" },
  { key: "growth_rate", label: "Growth in the forecast years" },
  { key: "terminal_growth_rate", label: "Terminal growth" },
  { key: "payout_ratio", label: "Payout ratio (dividend discount)" },
];
const PERCENT = /^-?\d+(\.\d+)?$/;
const EMPTY: Percentages = { cost_of_equity: "", growth_rate: "", terminal_growth_rate: "", payout_ratio: "" };

interface FormState {
  years: string;
  note: string;
  /** Percentages as typed; `null` for a scenario left out (bear and bull are optional). */
  scenarios: Record<ValuationScenario, Percentages | null>;
}

/** Assumptions (a run's, or the market defaults) as the form's percentages. */
function stateFrom(entered: ValuationModelRunCreate | ValuationModelDefaults): FormState {
  const percentages = (entered: ScenarioAssumptions | null | undefined): Percentages | null =>
    entered
      ? {
          cost_of_equity: shiftDecimal(String(entered.cost_of_equity), 2),
          growth_rate: shiftDecimal(String(entered.growth_rate), 2),
          terminal_growth_rate: shiftDecimal(String(entered.terminal_growth_rate), 2),
          payout_ratio: shiftDecimal(String(entered.payout_ratio), 2),
        }
      : null;
  const { scenarios } = entered;
  return {
    years: String(entered.forecast_years),
    note: entered.note ?? "",
    scenarios: {
      bear: percentages(scenarios.bear),
      base: percentages(scenarios.base) ?? { ...EMPTY },
      bull: percentages(scenarios.bull),
    },
  };
}

/** The latest run's assumptions, or empty fields until the owner enters or fills them. */
function initialState(run: ValuationModelRun | null | undefined): FormState {
  if (!run) return { years: "", note: "", scenarios: { bear: null, base: { ...EMPTY }, bull: null } };
  return stateFrom({ ...run.assumptions, note: run.note });
}

/** One scenario's percentages as exact fraction strings (never floats), or what is wrong. */
function toFractions(scenario: ValuationScenario, entered: Percentages): ScenarioAssumptions | string {
  for (const { key, label } of FIELDS) {
    if (!PERCENT.test(entered[key].trim())) {
      return `${SCENARIO_NAMES[scenario]} case: enter ${label.toLowerCase()} as a percentage.`;
    }
  }
  return {
    cost_of_equity: shiftDecimal(entered.cost_of_equity, -2),
    growth_rate: shiftDecimal(entered.growth_rate, -2),
    terminal_growth_rate: shiftDecimal(entered.terminal_growth_rate, -2),
    payout_ratio: shiftDecimal(entered.payout_ratio, -2),
  };
}

/** The request, or what is wrong with the form. The API checks the rest (terminal growth below cost of equity). */
function buildRequest(state: FormState): ValuationModelRunCreate | string {
  const years = Number(state.years);
  if (!Number.isInteger(years) || years < 1 || years > 20) return "Forecast years must be a whole number from 1 to 20.";
  const scenarios: Partial<Record<ValuationScenario, ScenarioAssumptions>> = {};
  for (const scenario of SCENARIOS) {
    const entered = state.scenarios[scenario];
    if (!entered) continue;
    const fractions = toFractions(scenario, entered);
    if (typeof fractions === "string") return fractions;
    scenarios[scenario] = fractions;
  }
  if (!scenarios.base) return "The base case is required.";
  return {
    forecast_years: years,
    scenarios: { base: scenarios.base, bear: scenarios.bear ?? null, bull: scenarios.bull ?? null },
    note: state.note.trim() || null,
  };
}

function AssumptionsForm({
  symbol,
  scope,
  latest,
}: {
  symbol: string;
  scope: StatementScope;
  latest: ValuationModelRun | null;
}) {
  const queryClient = useQueryClient();
  const [state, setState] = useState(() => initialState(latest));
  const [problem, setProblem] = useState<string | null>(null);
  const mutation = useMutation({
    mutationFn: (body: ValuationModelRunCreate) =>
      apiPost<ValuationModelRun>(`/companies/${encodeURIComponent(symbol)}/valuation-model-runs`, {
        params: { scope },
        body,
        timeoutMs: 60_000,
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.valuationModels(symbol, scope) }),
  });
  const defaults = useMutation({
    mutationFn: () =>
      apiGet<ValuationModelDefaults>(`/companies/${encodeURIComponent(symbol)}/valuation-model-runs/defaults`, {
        params: { scope },
      }),
    onSuccess: (entered) => {
      setProblem(null);
      setState(stateFrom(entered));
    },
  });

  function setField(scenario: ValuationScenario, key: Field, value: string) {
    setState((s) => ({ ...s, scenarios: { ...s.scenarios, [scenario]: { ...(s.scenarios[scenario] ?? EMPTY), [key]: value } } }));
  }

  function toggle(scenario: ValuationScenario, included: boolean) {
    setState((s) => ({ ...s, scenarios: { ...s.scenarios, [scenario]: included ? { ...EMPTY } : null } }));
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const request = buildRequest(state);
    if (typeof request === "string") {
      setProblem(request);
      return;
    }
    setProblem(null);
    mutation.mutate(request);
  }

  return (
    <form
      id="valuation-assumptions"
      onSubmit={submit}
      aria-label="Valuation assumptions"
      className="flex scroll-mt-6 flex-col gap-4 rounded-lg border border-info/20 bg-info-soft/40 p-4"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex flex-col gap-0.5">
          <h4 className="flex items-center gap-2 text-sm font-semibold">
            <span aria-hidden className="inline-block size-2 rounded-sm bg-info" />
            Your assumptions
          </h4>
          <p className="text-xs text-muted-foreground">
            As percentages, or the market defaults to start from. They are stored with the run.
          </p>
        </div>
        <Button type="button" variant="outline" size="sm" onClick={() => defaults.mutate()} disabled={defaults.isPending}>
          {defaults.isPending ? "Filling…" : "Fill with market defaults"}
        </Button>
      </div>
      <div className="overflow-x-auto">
        <Table framed>
          <TableHeader>
            <TableRow>
              <TableHead>Assumption (%)</TableHead>
              {SCENARIOS.map((scenario) => (
                <TableHead key={scenario}>
                  {scenario === "base" ? (
                    "Base"
                  ) : (
                    <label className="flex items-center gap-1.5">
                      <input
                        type="checkbox"
                        checked={state.scenarios[scenario] !== null}
                        onChange={(e) => toggle(scenario, e.target.checked)}
                      />
                      {SCENARIO_NAMES[scenario]}
                    </label>
                  )}
                </TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {FIELDS.map(({ key, label }) => (
              <TableRow key={key}>
                <TableCell>{label}</TableCell>
                {SCENARIOS.map((scenario) => {
                  const values = state.scenarios[scenario];
                  return (
                    <TableCell key={scenario}>
                      {values ? (
                        <Input
                          inputMode="decimal"
                          aria-label={`${SCENARIO_NAMES[scenario]}: ${label} (%)`}
                          value={values[key]}
                          onChange={(e) => setField(scenario, key, e.target.value)}
                          className={cn("w-24 tabular-nums", ASSUMPTION)}
                        />
                      ) : (
                        <span className="text-xs text-muted-foreground">—</span>
                      )}
                    </TableCell>
                  );
                })}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
      <div className="grid gap-4 sm:grid-cols-[auto_1fr]">
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="model-years">Forecast years before the terminal value</Label>
        <Input
          id="model-years"
          inputMode="numeric"
          value={state.years}
          onChange={(e) => setState((s) => ({ ...s, years: e.target.value }))}
          className={cn("w-24 bg-card tabular-nums", ASSUMPTION)}
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="model-note">Why these assumptions (optional)</Label>
        <Textarea
          id="model-note"
          value={state.note}
          onChange={(e) => setState((s) => ({ ...s, note: e.target.value }))}
          maxLength={2000}
          className="bg-card"
        />
      </div>
      </div>
      <div className="flex flex-col items-start gap-1">
        <Button type="submit" size="sm" disabled={mutation.isPending}>
          <Calculator data-icon="inline-start" />
          {mutation.isPending ? "Valuing…" : "Run the models"}
        </Button>
        {problem || mutation.isError || defaults.isError ? (
          <p role="alert" className="text-xs text-destructive">
            {problem ?? errorMessage(mutation.error ?? defaults.error)}
          </p>
        ) : null}
      </div>
    </form>
  );
}

/** The assumptions this run used (not the form's, which may since have changed), and where any came from. */
function AssumptionsUsed({ run }: { run: ValuationModelRun }) {
  const { assumptions } = run;
  const scenarios = SCENARIOS.filter((s) => assumptions.scenarios[s]);
  const payout = assumptions.payout_provenance;
  return (
    <section aria-label="Assumptions used" className="flex flex-col gap-2">
      <h4 className="flex flex-wrap items-center gap-2 text-sm font-medium">
        <span aria-hidden className="inline-block size-2 rounded-sm bg-info" />
        Assumptions used in this run
        <span className="font-normal text-muted-foreground">· {assumptions.forecast_years} forecast years</span>
        {assumptions.defaults_version ? (
          <Badge variant="info">Market defaults {assumptions.defaults_version}</Badge>
        ) : (
          <Badge variant="info">Entered</Badge>
        )}
      </h4>
      <Table framed aria-label="Assumptions used in this run">
        <TableHeader>
          <TableRow>
            <TableHead>Assumption</TableHead>
            {scenarios.map((s) => (
              <TableHead key={s} className="text-right">
                {SCENARIO_NAMES[s]}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {FIELDS.map(({ key, label }) => (
            <TableRow key={key}>
              <TableCell>{label}</TableCell>
              {scenarios.map((s) => {
                const value = assumptions.scenarios[s]?.[key];
                return (
                  <TableCell key={s} className={cn("text-right tabular-nums", ASSUMPTION)}>
                    {value === undefined || value === null ? "—" : formatMetric(String(value), "ratio", null)}
                  </TableCell>
                );
              })}
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {payout?.method === "average_of_matched_years" ? (
        <p className="text-xs text-warning">
          Payout ratio worked out from {payout.years.length} matched years of third-party dividends
          {payout.capped ? ", capped" : ""}; the dividend discount values are provisional.
        </p>
      ) : null}
    </section>
  );
}

function Results({ run, status }: { run: ValuationModelRun; status: ValuationModelStatus }) {
  const [selected, setSelected] = useState<string | null>(null);
  // The models' values: an alternative free cash flow base is shown apart, for comparison.
  const primary = run.results.filter((r) => r.primary !== false);
  const scenarios = SCENARIOS.filter((s) => primary.some((r) => r.scenario === s));
  const models = [...new Set(primary.map((r) => r.model))];
  const chosen = primary.filter((r) => r.model === selected);
  const bases = new Set(primary.map((r) => r.base_method ?? null));
  const tables = run.sensitivities.filter((t) => bases.has(t.base_method ?? null));
  const stale = status.stale_reasons.map((s) => s.message).join("; ");

  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm text-muted-foreground">
        {status.latest_is_current ? null : (
          <Badge variant="warning" className="mr-2">
            Out of date
          </Badge>
        )}
        At {run.currency} {formatDecimal(run.price, 2, 2)}, the final price on {formatDate(run.price_date)}.{" "}
        {run.computed_count} computed
        {run.provisional_count ? ` (${run.provisional_count} provisional)` : ""}, {run.blocked_count} blocked ·{" "}
        {run.model_version}, {formatDateTime(run.created_at)}, {run.assumptions.forecast_years} forecast years
        {status.latest_is_current ? "" : ` · out of date: ${stale || "the price or inputs have changed since"}`}
      </p>
      {run.note ? <p className="border-l-2 border-info/40 pl-3 text-sm">Your note: {run.note}</p> : null}
      <Table framed aria-label="Model values">
        <TableHeader>
          <TableRow>
            <TableHead>Model</TableHead>
            <TableHead>Grows</TableHead>
            {scenarios.map((s) => (
              <TableHead key={s} className="text-right">
                {SCENARIO_NAMES[s]}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {models.map((model) => {
            const values = primary.filter((r) => r.model === model);
            const first = values[0]!;
            return (
              <TableRow key={model} data-state={selected === model ? "selected" : undefined}>
                <TableCell>
                  <button
                    type="button"
                    onClick={() => setSelected(selected === model ? null : model)}
                    aria-pressed={selected === model}
                    title={first.reason ?? first.formula}
                    className="-mx-1 rounded px-1 text-left font-medium underline-offset-2 hover:underline focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none"
                  >
                    {first.name}
                  </button>
                </TableCell>
                <TableCell className="text-muted-foreground">
                  {first.fcf_base
                    ? `${first.fcf_base.name}, ${first.fcf_base.label}`
                    : first.period_end
                      ? formatPeriod(first.period_type, first.period_end)
                      : ""}
                </TableCell>
                {scenarios.map((s) => {
                  const value = values.find((v) => v.scenario === s);
                  return (
                    <TableCell key={s} className="text-right tabular-nums">
                      {value ? <PerShare value={value} currency={run.currency} /> : null}
                    </TableCell>
                  );
                })}
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
      <p className="text-xs text-muted-foreground">
        † Provisional: uses a third-party figure. Discounted cash flow: the primary free cash flow base (the last
        fiscal year&apos;s operating cash flow plus capital expenditure), grown and discounted at the cost of equity,
        divided by shares in issue. Dividend discount: trailing-twelve-month EPS times the payout ratio. Values only;
        no buy, hold or sell view is implied.
      </p>
      {chosen.length ? (
        <section aria-label="Model details" className="flex flex-col gap-3 rounded-lg border border-info/20 bg-info-soft/50 p-4">
          <h4 className="text-sm font-medium">{chosen[0]!.name}</h4>
          <MetricValueDetails value={chosen[0]!} />
          <Breakdown values={chosen} currency={run.currency} />
        </section>
      ) : null}
      <AssumptionsUsed run={run} />
      {tables.map((table) => (
        <SensitivityTable
          key={table.model}
          table={table}
          name={primary.find((r) => r.model === table.model)?.name ?? table.model}
          currency={run.currency}
          price={run.price}
        />
      ))}
      <DcfBases run={run} />
    </div>
  );
}

/**
 * Discounted cash flow and dividend discount values with the owner's
 * assumptions: the form (prefilled from the latest run), the latest run's
 * values per scenario, and sensitivity tables around the base case.
 */
export function ValuationModels({ symbol, scope }: { symbol: string; scope: StatementScope }) {
  const status = useValuationModels(symbol, scope);
  const run = status.data?.latest_run ?? null;
  return (
    <section id="valuation-models" aria-label="Valuation models" className="flex scroll-mt-6 flex-col gap-4">
      <SectionHeader
        as="h3"
        title="Intrinsic models"
        description="Discounted cash flow and dividend discount: calculated estimates from verified inputs and your assumptions"
      />
      {status.isPending ? <Loading label="Loading valuation models…" /> : null}
      {status.isError ? <QueryError error={status.error} /> : null}
      {status.data ? (
        <>
          {/* Keyed by run, so the form refills from the run just stored. */}
          <AssumptionsForm key={run?.id ?? "none"} symbol={symbol} scope={scope} latest={run} />
          {run ? (
            <Results run={run} status={status.data} />
          ) : (
            <p className="text-sm text-muted-foreground">No model run in this scope yet.</p>
          )}
        </>
      ) : null}
    </section>
  );
}
