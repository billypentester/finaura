"use client";

import type { DividendIssue, DividendRefresh, StatementScope } from "@finura/shared-types";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";

import { Loading } from "@/components/loading";
import { QueryError, errorMessage } from "@/components/query-error";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { apiPost } from "@/lib/api-client";
import { formatDate, formatDateTime, formatDecimal } from "@/lib/format";
import { queryKeys, useDividends } from "@/lib/queries";

import { DividendAnalysis } from "./dividend-analysis";

const ISSUES: Record<DividendIssue, { label: string; explanation: string }> = {
  year_only_date: {
    label: "no ex-date",
    explanation: "The source dates it 1 January, its placeholder for a year whose ex-dates it lacks; it may be a whole year's total.",
  },
  payout_mismatch: {
    label: "payout mismatch",
    explanation: "The dividend per share is not the payout percentage of the face value.",
  },
  possible_duplicate: {
    label: "possible duplicate",
    explanation: "An earlier dividend of the same amount is listed within 14 days.",
  },
};

function describeRefresh(result: DividendRefresh): string {
  const parts = [`${result.received} received`, `${result.inserted} new`];
  if (result.revisions.length) parts.push(`${result.revisions.length} revisions reported (stored values kept)`);
  if (result.no_longer_listed) parts.push(`${result.no_longer_listed} no longer listed (kept)`);
  return parts.join(", ");
}

function RefreshDividendsButton({ symbol }: { symbol: string }) {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: () =>
      apiPost<DividendRefresh>(`/companies/${encodeURIComponent(symbol)}/dividends/refresh`, { timeoutMs: 60_000 }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.dividends(symbol) }),
  });
  return (
    <div className="flex flex-col items-start gap-1">
      <Button variant="outline" size="sm" onClick={() => mutation.mutate()} disabled={mutation.isPending}>
        <RefreshCw data-icon="inline-start" className={mutation.isPending ? "animate-spin" : undefined} />
        {mutation.isPending ? "Fetching…" : "Refresh dividends"}
      </Button>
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

/**
 * The dividend analysis by fiscal year (`scope` chooses the EPS), then the
 * dated history from a third-party source with every quality issue next to its row.
 */
export function DividendsPanel({ symbol, scope }: { symbol: string; scope: StatementScope }) {
  const dividends = useDividends(symbol);
  const items = dividends.data?.items ?? [];
  const flagged = new Set(items.flatMap((d) => d.issues));
  return (
    <div className="flex flex-col gap-4">
      <RefreshDividendsButton symbol={symbol} />
      <DividendAnalysis symbol={symbol} scope={scope} />
      <h3 className="text-base font-medium">Dividends as listed</h3>
      {dividends.isPending ? <Loading label="Loading dividends…" /> : null}
      {dividends.isError ? <QueryError error={dividends.error} /> : null}
      {dividends.data ? (
        <>
          <p className="text-sm text-muted-foreground">
            Third-party data ({dividends.data.attribution ?? dividends.data.source}), not read from the company&apos;s
            reports.{" "}
            {items[0] ? `Retrieved ${formatDateTime(items[0].retrieved_at)}.` : ""}
          </p>
          {items.length ? (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Ex-date</TableHead>
                  <TableHead className="text-right">Per share</TableHead>
                  <TableHead className="text-right">Payout</TableHead>
                  <TableHead>Issues</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {items.map((d) => (
                  <TableRow key={d.source_reference}>
                    <TableCell>{d.ex_date ? formatDate(d.ex_date) : `${d.year} (year only)`}</TableCell>
                    <TableCell className="text-right tabular-nums">
                      {d.currency} {formatDecimal(d.dividend_per_share, 4, 2)}
                    </TableCell>
                    <TableCell className="text-right tabular-nums">
                      {formatDecimal(d.payout_percent, 2)}% of {formatDecimal(d.face_value, 2)}
                    </TableCell>
                    <TableCell>
                      <span className="flex flex-wrap gap-1">
                        {d.issues.map((issue) => (
                          <Badge key={issue} variant="outline" title={ISSUES[issue].explanation}>
                            {ISSUES[issue].label}
                          </Badge>
                        ))}
                      </span>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          ) : (
            <p className="text-sm text-muted-foreground">No dividends have been fetched yet.</p>
          )}
          {flagged.size ? (
            <ul className="flex flex-col gap-1 text-xs text-muted-foreground">
              {[...flagged].map((issue) => (
                <li key={issue}>
                  <span className="font-medium">{ISSUES[issue].label}:</span> {ISSUES[issue].explanation}
                </li>
              ))}
            </ul>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
