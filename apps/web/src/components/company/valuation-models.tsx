"use client";

import type {
  ScenarioAssumptions,
  Sensitivity,
  StatementScope,
  ValuationModelRun,
  ValuationModelDefaults,
  ValuationModelRunCreate,
  ValuationModelValue,
  ValuationScenario,
} from "@finura/shared-types";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { cn } from "cn";
import { Calculator } from "lucide-react";
import { type FormEvent, useState } from "react";

import { Loading } from "@/components/loading";
import { QueryError, errorMessage } from "@/components/query-error";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { apiGet, apiPost } from "@/lib/api-client";
import { formatDate, formatDateTime, formatDecimal, formatMetric, formatMoney, formatPeriod, shiftDecimal } from "@/lib/format";
import { queryKeys, useValuationModels } from "@/lib/queries";

import { MetricValueDetails } from "./metric-table";

type Field = keyof ScenarioAssumptions;
type Percentages = Record<Field, string>;

const FIELDS: { key: Field; label: string }[] = [
  { key: "cost_of_equity", label: "Cost of equity" },
  { key: "growth_rate", label: "Growth in the forecast years" },
  { key: "terminal_growth_rate", label: "Terminal growth" },
  { key: "payout_ratio", label: "Payout ratio (dividend discount)" },
];
const SCENARIOS: ValuationScenario[] = ["bear", "base", "bull"];
const SCENARIO_NAMES: Record<ValuationScenario, string> = { bear: "Bear", base: "Base", bull: "Bull" };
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
    <form onSubmit={submit} aria-label="Valuation assumptions" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-muted-foreground">
          Your assumptions as percentages, or the market defaults to start from. They are stored with the run.
        </p>
        <Button type="button" variant="ghost" size="sm" onClick={() => defaults.mutate()} disabled={defaults.isPending}>
          {defaults.isPending ? "Filling…" : "Fill with market defaults"}
        </Button>
      </div>
      <div className="overflow-x-auto">
        <Table>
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
                          className="w-24"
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
      <div className="flex flex-col gap-1">
        <Label htmlFor="model-years">Forecast years before the terminal value</Label>
        <Input
          id="model-years"
          inputMode="numeric"
          value={state.years}
          onChange={(e) => setState((s) => ({ ...s, years: e.target.value }))}
          className="w-24"
        />
      </div>
      <div className="flex flex-col gap-1">
        <Label htmlFor="model-note">Why these assumptions (optional)</Label>
        <Textarea
          id="model-note"
          value={state.note}
          onChange={(e) => setState((s) => ({ ...s, note: e.target.value }))}
          maxLength={2000}
        />
      </div>
      <div className="flex flex-col items-start gap-1">
        <Button type="submit" variant="outline" size="sm" disabled={mutation.isPending}>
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

function PerShare({ value, currency }: { value: ValuationModelValue; currency: string }) {
  if (value.status !== "computed" || value.value_per_share === null) {
    return (
      <span className="text-xs text-muted-foreground" title={value.reason ?? undefined}>
        blocked
      </span>
    );
  }
  return (
    <span className={cn("flex flex-col items-end", value.provisional && "text-muted-foreground italic")}>
      <span>
        {currency} {formatDecimal(value.value_per_share, 2, 2)}
        {value.provisional ? <sup aria-label="provisional, third-party">†</sup> : null}
      </span>
      {value.difference_to_price !== null ? (
        <span className="text-xs text-muted-foreground">
          {formatMetric(value.difference_to_price, "ratio", null)} against the price
        </span>
      ) : null}
    </span>
  );
}

function Breakdown({ values, currency }: { values: ValuationModelValue[]; currency: string }) {
  const computed = values.filter((v) => v.breakdown);
  if (!computed.length) return null;
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Scenario</TableHead>
          <TableHead className="text-right">Base amount</TableHead>
          <TableHead className="text-right">Forecast years (present value)</TableHead>
          <TableHead className="text-right">Terminal value (present value)</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {computed.map((v) => (
          <TableRow key={v.scenario}>
            <TableCell>{SCENARIO_NAMES[v.scenario]}</TableCell>
            {[v.breakdown!.base, v.breakdown!.present_value_forecast, v.breakdown!.present_value_terminal].map((amount, i) => (
              <TableCell key={i} className="text-right tabular-nums">
                {v.model === "dcf" ? formatMoney(amount, currency) : `${currency} ${formatDecimal(amount, 2, 2)}`}
              </TableCell>
            ))}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function SensitivityTable({ table, name, currency }: { table: Sensitivity; name: string; currency: string }) {
  const middle = Math.floor(table.cost_of_equity.length / 2);
  return (
    <div className="flex flex-col gap-1">
      <h5 className="text-sm font-medium">{name}: value per share, base case</h5>
      <div className="overflow-x-auto">
        <Table aria-label={`${name} sensitivity`}>
          <TableHeader>
            <TableRow>
              <TableHead>Cost of equity ↓ / terminal growth →</TableHead>
              {table.terminal_growth_rate.map((growth) => (
                <TableHead key={growth} className="text-right">
                  {formatMetric(growth, "ratio", null)}
                </TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {table.cost_of_equity.map((rate, row) => (
              <TableRow key={rate}>
                <TableCell>{formatMetric(rate, "ratio", null)}</TableCell>
                {table.values[row]!.map((cell, column) => (
                  <TableCell
                    key={column}
                    className={cn("text-right tabular-nums", row === middle && column === middle && "font-semibold")}
                  >
                    {cell === null ? "—" : `${currency} ${formatDecimal(cell, 2, 2)}`}
                  </TableCell>
                ))}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}

function Results({ run, current }: { run: ValuationModelRun; current: boolean }) {
  const [selected, setSelected] = useState<string | null>(null);
  const scenarios = SCENARIOS.filter((s) => run.results.some((r) => r.scenario === s));
  const models = [...new Set(run.results.map((r) => r.model))];
  const chosen = run.results.filter((r) => r.model === selected);

  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm text-muted-foreground">
        At {run.currency} {formatDecimal(run.price, 2, 2)}, the final price on {formatDate(run.price_date)}.{" "}
        {run.computed_count} computed
        {run.provisional_count ? ` (${run.provisional_count} provisional)` : ""}, {run.blocked_count} blocked ·{" "}
        {run.model_version}, {formatDateTime(run.created_at)}, {run.assumptions.forecast_years} forecast years
        {current ? "" : " · out of date: the price or inputs have changed since"}
      </p>
      {run.note ? <p className="text-sm">Your note: {run.note}</p> : null}
      <Table>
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
            const values = run.results.filter((r) => r.model === model);
            const first = values[0]!;
            return (
              <TableRow key={model}>
                <TableCell>
                  <button
                    type="button"
                    onClick={() => setSelected(selected === model ? null : model)}
                    aria-pressed={selected === model}
                    title={first.reason ?? first.formula}
                    className="rounded px-1 text-left underline-offset-2 hover:underline aria-pressed:bg-muted"
                  >
                    {first.name}
                  </button>
                </TableCell>
                <TableCell className="text-muted-foreground">
                  {first.period_end ? formatPeriod(first.period_type, first.period_end) : ""}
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
        † Provisional: uses a third-party figure. Discounted cash flow: the last fiscal year&apos;s operating cash flow
        plus capital expenditure, grown and discounted at the cost of equity, divided by shares in issue. Dividend
        discount: trailing-twelve-month EPS times the payout ratio. Values only; no buy, hold or sell view is implied.
      </p>
      {chosen.length ? (
        <section aria-label="Model details" className="flex flex-col gap-2 rounded-lg border bg-muted/30 p-3">
          <h4 className="text-sm font-medium">{chosen[0]!.name}</h4>
          <MetricValueDetails value={chosen[0]!} />
          <Breakdown values={chosen} currency={run.currency} />
        </section>
      ) : null}
      {run.sensitivities.map((table) => (
        <SensitivityTable
          key={table.model}
          table={table}
          name={run.results.find((r) => r.model === table.model)?.name ?? table.model}
          currency={run.currency}
        />
      ))}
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
    <section aria-label="Valuation models" className="flex flex-col gap-4">
      <h3 className="text-base font-medium">Discounted cash flow and dividend discount</h3>
      {status.isPending ? <Loading label="Loading valuation models…" /> : null}
      {status.isError ? <QueryError error={status.error} /> : null}
      {status.data ? (
        <>
          {/* Keyed by run, so the form refills from the run just stored. */}
          <AssumptionsForm key={run?.id ?? "none"} symbol={symbol} scope={scope} latest={run} />
          {run ? (
            <Results run={run} current={status.data.latest_is_current} />
          ) : (
            <p className="text-sm text-muted-foreground">No model run in this scope yet.</p>
          )}
        </>
      ) : null}
    </section>
  );
}
