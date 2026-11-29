"use client";

import type {
  CalculationRun,
  CalculationStatus,
  Company,
  CompanyResolution,
  StatementScope,
  ValuationModelStatus,
  ValuationRun,
} from "@finura/shared-types";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";

import { runCalculations } from "@/components/company/company-actions";
import { CompanyHeading, CompanySnapshot } from "@/components/company/company-snapshot";
import { PriceSummary } from "@/components/company/price-summary";
import { Loading } from "@/components/loading";
import { QueryError } from "@/components/query-error";
import { Button, buttonVariants } from "@/components/ui/button";
import { apiGet, apiPost } from "@/lib/api-client";
import { preferredScope } from "@/lib/analysis";
import { formatDate, formatDecimal, formatMetric, humanize } from "@/lib/format";
import { queryKeys, resolveCompany, useCompanies, usePrices } from "@/lib/queries";

/** Ask the analyst a follow-up, as if the user had typed it. */
export type Ask = (text: string) => void;

export const EXAMPLES = ["Analyze FFC", "Price of EFERT", "Value OGDC", "What is FFC's outlook?", "help"];

export function HelpReply({ onAsk }: { onAsk: Ask }) {
  return (
    <div className="flex flex-col gap-2 text-sm">
      <p>I can answer from Finura&apos;s verified data and deterministic calculations:</p>
      <ul className="list-disc pl-5">
        <li>
          <strong>Analyze FFC</strong>: price, metrics calculated from verified facts (provisional ones marked †), and what is missing.
        </li>
        <li>
          <strong>Price of EFERT</strong>: the latest close and recent price history.
        </li>
        <li>
          <strong>Value OGDC</strong>: valuation multiples at the latest price, and your latest discounted cash flow
          and dividend discount run.
        </li>
        <li>
          <strong>What is FFC&apos;s outlook?</strong>: any other question goes to the AI analyst (Gemini or a local
          Ollama model), which explains the company&apos;s brief. Figures it states that Finura does not hold are flagged.
        </li>
      </ul>
      <p className="text-muted-foreground">
        Use a PSX symbol or a registered company&apos;s full name. A question without one is about the company
        discussed last.
      </p>
      <div className="flex flex-wrap gap-2">
        {EXAMPLES.slice(0, 4).map((example) => (
          <Button key={example} variant="outline" size="sm" onClick={() => onAsk(example)}>
            {example}
          </Button>
        ))}
      </div>
    </div>
  );
}

function NotResolved({ resolution, onAsk }: { resolution: CompanyResolution; onAsk: Ask }) {
  const companies = useCompanies();
  if (resolution.status === "candidates") {
    return (
      <div className="flex flex-col gap-2 text-sm">
        <p>&ldquo;{resolution.query}&rdquo; matches more than one company. Which one did you mean?</p>
        <div className="flex flex-wrap gap-2">
          {resolution.candidates.map((c) => (
            <Button key={c.id} variant="outline" size="sm" onClick={() => onAsk(`Analyze ${c.symbol}`)}>
              {c.symbol} · {c.name}
            </Button>
          ))}
        </div>
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-2 text-sm">
      <p>
        No registered company matches &ldquo;{resolution.query}&rdquo;. I only analyze companies whose
        identity has been registered, so I don&apos;t guess.
      </p>
      {companies.data?.items.length ? (
        <div className="flex flex-wrap gap-2">
          {companies.data.items.map((c) => (
            <Button key={c.id} variant="outline" size="sm" onClick={() => onAsk(`Analyze ${c.symbol}`)}>
              {c.symbol}
            </Button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

interface Analysis {
  company: Company;
  scope: StatementScope;
  factCount: number;
  run: CalculationRun | null;
}

type Resolved = { resolution: CompanyResolution; analysis: Analysis | null };

/**
 * Resolve the company, choose the scope with more verified facts, and make
 * sure its calculation reflects the current facts (the API returns the stored
 * run when nothing changed, so this is safe to repeat).
 */
async function analyze(company: string, signal: AbortSignal): Promise<Resolved> {
  const resolution = await resolveCompany(company, signal);
  if (resolution.status !== "resolved" || !resolution.company) return { resolution, analysis: null };
  const { symbol } = resolution.company;
  const { scope, status } = await chooseScope(symbol, signal);
  const run =
    status.fact_count > 0 && !status.latest_is_current
      ? await runCalculations(symbol, scope)
      : status.latest_run;
  return {
    resolution,
    analysis: { company: resolution.company, scope, factCount: status.fact_count, run },
  };
}

/** The scope with more verified facts, and its calculation status. */
async function chooseScope(
  symbol: string,
  signal: AbortSignal,
): Promise<{ scope: StatementScope; status: CalculationStatus }> {
  const path = `/companies/${encodeURIComponent(symbol)}/calculation-runs/latest`;
  const statusOf = (scope: StatementScope) =>
    apiGet<CalculationStatus>(path, { signal, params: { scope } });
  const [consolidated, unconsolidated] = await Promise.all([
    statusOf("consolidated"),
    statusOf("unconsolidated"),
  ]);
  const scope = preferredScope({
    consolidated: consolidated.fact_count,
    unconsolidated: unconsolidated.fact_count,
  });
  return { scope, status: scope === "consolidated" ? consolidated : unconsolidated };
}

export function AnalysisReply({ messageId, company, onAsk }: { messageId: string; company: string; onAsk: Ask }) {
  const queryClient = useQueryClient();
  const result = useQuery({
    // One answer per message: asking again creates a new message.
    queryKey: ["analysis", messageId],
    queryFn: async ({ signal }) => {
      const resolved = await analyze(company, signal);
      const symbol = resolved.analysis?.company.symbol;
      if (symbol) await queryClient.invalidateQueries({ queryKey: ["company", symbol, "calculations"] });
      return resolved;
    },
    staleTime: Infinity,
    gcTime: Infinity,
    retry: false,
  });

  if (result.isPending) return <Loading label={`Analyzing ${company}…`} />;
  if (result.isError) return <QueryError error={result.error} title="The analysis could not be completed" />;
  const { resolution, analysis } = result.data;
  if (!analysis) return <NotResolved resolution={resolution} onAsk={onAsk} />;
  return (
    <div className="flex flex-col gap-4">
      <CompanySnapshot
        company={analysis.company}
        scope={analysis.scope}
        run={analysis.run}
        factCount={analysis.factCount}
        runIsCurrent
      />
      <div className="flex flex-wrap gap-2">
        <Link href={`/companies/${analysis.company.symbol}`} className={buttonVariants({ size: "sm" })}>
          Open full report
        </Link>
        <Link
          href={`/companies/${analysis.company.symbol}?tab=financials`}
          className={buttonVariants({ variant: "outline", size: "sm" })}
        >
          Verified financials
        </Link>
        <Button variant="outline" size="sm" onClick={() => onAsk(`Value ${analysis.company.symbol}`)}>
          Valuation
        </Button>
      </div>
    </div>
  );
}

function CompanyPrices({ company }: { company: Company }) {
  const prices = usePrices(company.symbol, 90);
  return (
    <div className="flex flex-col gap-3">
      <CompanyHeading company={company} />
      {prices.isPending ? <Loading label="Loading prices…" /> : null}
      {prices.isError ? <QueryError error={prices.error} /> : null}
      {prices.data ? <PriceSummary data={prices.data} /> : null}
      <Link
        href={`/companies/${company.symbol}?tab=prices`}
        className={buttonVariants({ variant: "outline", size: "sm", className: "w-fit" })}
      >
        Price history
      </Link>
    </div>
  );
}

export function PricesReply({ company, onAsk }: { company: string; onAsk: Ask }) {
  const resolution = useQuery({
    queryKey: queryKeys.resolve(company),
    queryFn: ({ signal }) => resolveCompany(company, signal),
  });
  if (resolution.isPending) return <Loading label={`Finding ${company}…`} />;
  if (resolution.isError) return <QueryError error={resolution.error} />;
  if (resolution.data.status !== "resolved" || !resolution.data.company) {
    return <NotResolved resolution={resolution.data} onAsk={onAsk} />;
  }
  return <CompanyPrices company={resolution.data.company} />;
}

interface Valuation {
  company: Company;
  scope: StatementScope;
  run: ValuationRun;
  models: ValuationModelStatus;
}

/**
 * Resolve the company, choose its scope as the analysis does, and value it at
 * the latest final price (the API returns the stored run when nothing changed).
 * Model runs need the owner's assumptions, so the latest one is only read.
 */
async function valuate(
  company: string,
  signal: AbortSignal,
): Promise<{ resolution: CompanyResolution; valuation: Valuation | null }> {
  const resolution = await resolveCompany(company, signal);
  if (resolution.status !== "resolved" || !resolution.company) return { resolution, valuation: null };
  const { symbol } = resolution.company;
  const { scope } = await chooseScope(symbol, signal);
  const base = `/companies/${encodeURIComponent(symbol)}`;
  const [run, models] = await Promise.all([
    apiPost<ValuationRun>(`${base}/valuation-runs`, { signal, params: { scope }, timeoutMs: 60_000 }),
    apiGet<ValuationModelStatus>(`${base}/valuation-model-runs/latest`, { signal, params: { scope } }),
  ]);
  return { resolution, valuation: { company: resolution.company, scope, run, models } };
}

function Provisional({ provisional }: { provisional: boolean }) {
  return provisional ? <sup aria-label="provisional, third-party">†</sup> : null;
}

function ModelSummary({ models }: { models: ValuationModelStatus }) {
  const run = models.latest_run;
  if (!run) {
    return (
      <p className="text-muted-foreground">
        No discounted cash flow or dividend discount run yet: they need your assumptions, entered in the Valuation tab.
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-1">
      <p>
        Your latest model run ({formatDate(run.created_at)}, {run.assumptions.forecast_years} forecast years
        {models.latest_is_current ? "" : "; out of date, the price or inputs have changed since"}):
      </p>
      <ul className="list-disc pl-5">
        {run.results.map((r) => (
          <li key={`${r.model}-${r.scenario}`}>
            {r.name}, {r.scenario}:{" "}
            {r.value_per_share === null ? (
              <span className="text-muted-foreground">blocked ({r.reason})</span>
            ) : (
              <>
                {run.currency} {formatDecimal(r.value_per_share, 2, 2)}
                <Provisional provisional={r.provisional} />
                {r.difference_to_price !== null
                  ? ` (${formatMetric(r.difference_to_price, "ratio", null)} against the price)`
                  : ""}
              </>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function ValuationReply({ messageId, company, onAsk }: { messageId: string; company: string; onAsk: Ask }) {
  const queryClient = useQueryClient();
  const result = useQuery({
    queryKey: ["valuation-reply", messageId],
    queryFn: async ({ signal }) => {
      const found = await valuate(company, signal);
      if (found.valuation) {
        const { company: c, scope } = found.valuation;
        await queryClient.invalidateQueries({ queryKey: queryKeys.valuation(c.symbol, scope) });
      }
      return found;
    },
    staleTime: Infinity,
    gcTime: Infinity,
    retry: false,
  });

  if (result.isPending) return <Loading label={`Valuing ${company}…`} />;
  if (result.isError) return <QueryError error={result.error} title="The valuation could not be completed" />;
  const { resolution, valuation } = result.data;
  if (!valuation) return <NotResolved resolution={resolution} onAsk={onAsk} />;
  const { run } = valuation;
  return (
    <div className="flex flex-col gap-3 text-sm">
      <CompanyHeading company={valuation.company} />
      <p>
        At {run.currency} {formatDecimal(run.price, 2, 2)}, the final price on {formatDate(run.price_date)}, from{" "}
        {humanize(valuation.scope)} statements:
      </p>
      <ul className="list-disc pl-5">
        {run.results.map((r) => (
          <li key={r.key}>
            {r.name}:{" "}
            {r.value === null ? (
              <span className="text-muted-foreground">blocked ({r.reason})</span>
            ) : (
              <>
                {formatMetric(r.value, r.unit, run.currency)}
                <Provisional provisional={r.provisional} />
              </>
            )}
          </li>
        ))}
      </ul>
      <ModelSummary models={valuation.models} />
      <p className="text-xs text-muted-foreground">
        † Provisional: uses a third-party figure or third-party dividends. Values only; no buy, hold or sell view is
        implied.
      </p>
      <Link
        href={`/companies/${valuation.company.symbol}?tab=valuation`}
        className={buttonVariants({ variant: "outline", size: "sm", className: "w-fit" })}
      >
        Valuation tab
      </Link>
    </div>
  );
}
