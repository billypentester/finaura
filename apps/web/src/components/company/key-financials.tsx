"use client";

import type { Frequency, StatementScope } from "@finura/shared-types";
import { useState } from "react";

import { FigureLegend } from "@/components/evidence/figure";
import { FactProvenance, ThirdPartyProvenance } from "@/components/evidence/provenance";
import { Loading } from "@/components/loading";
import { QueryError } from "@/components/query-error";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatDate } from "@/lib/format";
import { keyFigures } from "@/lib/statements";
import { useStatement } from "@/lib/queries";

import { CellValue } from "./statement-table";

const KEY_LINES = [
  "revenue",
  "gross_profit",
  "profit_after_tax",
  "eps_basic",
  "total_assets",
  "total_equity",
  "net_cash_from_operating_activities",
] as const;
const PERIODS: Record<Frequency, number> = { annual: 3, quarterly: 4 };

/** The standard headline lines for the latest periods, from the annual or quarterly statements. */
export function KeyFinancials({
  symbol,
  scope,
  frequency = "annual",
}: {
  symbol: string;
  scope: StatementScope;
  frequency?: Frequency;
}) {
  const [selected, setSelected] = useState<string | null>(null);
  const queries = [
    useStatement(symbol, "income_statement", scope, frequency),
    useStatement(symbol, "balance_sheet", scope, frequency),
    useStatement(symbol, "cash_flow", scope, frequency),
  ];
  const failed = queries.find((q) => q.isError);
  if (failed?.error) return <QueryError error={failed.error} title="Statements could not be loaded" />;
  const statements = queries.flatMap((q) => (q.data ? [q.data] : []));
  if (statements.length < queries.length) return <Loading label="Loading statements…" />;

  const { columns, rows } = keyFigures(statements, KEY_LINES, PERIODS[frequency]);
  if (!columns.length) {
    return (
      <p className="text-sm text-muted-foreground">No {frequency} figures yet, verified or third-party.</p>
    );
  }
  const currency = statements[0]?.currency ?? "";
  const chosen = rows.flatMap((row) => row.cells.map((cell, i) => [`${row.key}|${i}`, cell] as const)).find(
    ([key]) => key === selected,
  )?.[1];
  return (
    <div className="flex flex-col gap-2">
      <Table framed>
          <TableHeader>
            <TableRow>
              <TableHead className="sticky left-0 min-w-40 bg-secondary">{currency} millions</TableHead>
              {columns.map((c) => (
                <TableHead key={c.period_end} className="text-right">
                  <span className="flex flex-col items-end leading-tight">
                    <span className="text-foreground">{c.label}</span>
                    <span className="font-normal">{formatDate(c.period_end)}</span>
                  </span>
                </TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((row) => (
              <TableRow key={row.key}>
                <TableCell className="sticky left-0 bg-card">{row.label}</TableCell>
                {row.cells.map((cell, i) => {
                  const key = `${row.key}|${i}`;
                  return (
                    <TableCell key={columns[i]?.period_end} className="text-right tabular-nums">
                      <CellValue
                        cell={cell}
                        selected={selected === key}
                        onSelect={() => setSelected(selected === key ? null : key)}
                      />
                    </TableCell>
                  );
                })}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      <FigureLegend
        verified="Verified fact: select any figure for its source"
        provisional={rows.some((r) => r.cells.some((c) => c?.third_party)) ? "Third-party figure: no verified fact covers it yet" : undefined}
        unavailable="Not reported or not yet extracted"
      >
        <span>Earnings per share in {currency}.</span>
      </FigureLegend>
      {chosen?.fact ? <FactProvenance fact={chosen.fact} /> : null}
      {chosen?.third_party ? <ThirdPartyProvenance value={chosen.third_party} /> : null}
    </div>
  );
}
