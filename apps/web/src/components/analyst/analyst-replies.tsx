"use client";

import type { CalculationRun, CalculationStatus, Company, CompanyResolution, StatementScope } from "@finura/shared-types";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";

import { runCalculations } from "@/components/company/company-actions";
import { CompanyHeading, CompanySnapshot } from "@/components/company/company-snapshot";
import { PriceSummary } from "@/components/company/price-summary";
import { Loading } from "@/components/loading";
import { QueryError } from "@/components/query-error";
import { Button, buttonVariants } from "@/components/ui/button";
import { apiGet } from "@/lib/api-client";
import { preferredScope } from "@/lib/analysis";
import { queryKeys, resolveCompany, useCompanies, usePrices } from "@/lib/queries";

/** Ask the analyst a follow-up, as if the user had typed it. */
export type Ask = (text: string) => void;

export const EXAMPLES = ["Analyze FFC", "Price of EFERT", "help"];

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
      </ul>
      <p className="text-muted-foreground">
        Use a PSX symbol or a registered company&apos;s full name. Written analysis and open questions need
        the AI analyst, which is not built yet.
      </p>
      <div className="flex flex-wrap gap-2">
        {EXAMPLES.slice(0, 2).map((example) => (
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
  const status = scope === "consolidated" ? consolidated : unconsolidated;
  const run =
    status.fact_count > 0 && !status.latest_is_current
      ? await runCalculations(symbol, scope)
      : status.latest_run;
  return {
    resolution,
    analysis: { company: resolution.company, scope, factCount: status.fact_count, run },
  };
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
