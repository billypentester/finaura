"use client";

import type { CalculationRun, PriceRefresh, StatementScope } from "@finura/shared-types";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Calculator, RefreshCw } from "lucide-react";
import { useState } from "react";

import { errorMessage } from "@/components/query-error";
import { Button } from "@/components/ui/button";
import { NativeSelect } from "@/components/ui/native-select";
import { apiPost } from "@/lib/api-client";
import { useHasRole } from "@/lib/queries";

/** Calculate metrics from the current verified facts (returns the stored run when unchanged). */
export function runCalculations(symbol: string, scope: StatementScope): Promise<CalculationRun> {
  return apiPost<CalculationRun>(`/companies/${encodeURIComponent(symbol)}/calculation-runs`, {
    params: { scope },
    timeoutMs: 60_000,
  });
}

export function RecalculateButton({ symbol, scope }: { symbol: string; scope: StatementScope }) {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: () => runCalculations(symbol, scope),
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: ["company", symbol, "calculations"] }),
        queryClient.invalidateQueries({ queryKey: ["company", symbol, "metric-table"] }),
      ]),
  });
  return (
    <div className="flex flex-col items-start gap-1">
      <Button variant="outline" size="sm" onClick={() => mutation.mutate()} disabled={mutation.isPending}>
        <Calculator data-icon="inline-start" />
        {mutation.isPending ? "Calculating…" : "Recalculate"}
      </Button>
      {mutation.isError ? (
        <p role="alert" className="text-xs text-destructive">
          {errorMessage(mutation.error)}
        </p>
      ) : null}
    </div>
  );
}

const DAY_OPTIONS = [
  { days: 30, label: "30 days" },
  { days: 365, label: "1 year" },
  { days: 1825, label: "5 years" },
];

function describeRefresh(result: PriceRefresh): string {
  const parts = [`${result.received} received`, `${result.inserted} new`];
  if (result.updated_provisional) parts.push(`${result.updated_provisional} intraday updated`);
  if (result.revisions.length) parts.push(`${result.revisions.length} revisions reported (stored prices kept)`);
  return parts.join(", ");
}

export function RefreshPricesButton({ symbol }: { symbol: string }) {
  const canIngest = useHasRole("ingest");
  const [days, setDays] = useState(30);
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: () =>
      apiPost<PriceRefresh>(`/companies/${encodeURIComponent(symbol)}/prices/refresh`, {
        params: { days },
        timeoutMs: 120_000,
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["company", symbol, "prices"] }),
  });
  if (!canIngest) return null;
  return (
    <div className="flex flex-col items-start gap-1">
      <div className="flex items-center gap-2">
        <NativeSelect
          aria-label="Days of prices to fetch"
          value={days}
          onChange={(e) => setDays(Number(e.target.value))}
        >
          {DAY_OPTIONS.map((o) => (
            <option key={o.days} value={o.days}>
              {o.label}
            </option>
          ))}
        </NativeSelect>
        <Button variant="outline" size="sm" onClick={() => mutation.mutate()} disabled={mutation.isPending}>
          <RefreshCw data-icon="inline-start" className={mutation.isPending ? "animate-spin" : undefined} />
          {mutation.isPending ? "Fetching…" : "Refresh prices"}
        </Button>
      </div>
      {mutation.isError ? (
        <p role="alert" className="text-xs text-destructive">
          {errorMessage(mutation.error)}
        </p>
      ) : null}
      {mutation.isSuccess ? (
        <p role="status" className="text-xs text-muted-foreground">
          {describeRefresh(mutation.data)}
        </p>
      ) : null}
    </div>
  );
}
