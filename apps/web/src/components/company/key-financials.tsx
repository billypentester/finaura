"use client";

import type { StatementScope } from "@finura/shared-types";

import { Loading } from "@/components/loading";
import { QueryError } from "@/components/query-error";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { keyFigures } from "@/lib/statements";
import { useStatement } from "@/lib/queries";

import { CellText } from "./statement-table";

const KEY_LINES = [
  "revenue",
  "gross_profit",
  "profit_after_tax",
  "eps_basic",
  "total_assets",
  "total_equity",
  "net_cash_from_operating_activities",
] as const;
const YEARS = 3;

/** The standard headline lines for the last few fiscal years, from the annual statements. */
export function KeyFinancials({ symbol, scope }: { symbol: string; scope: StatementScope }) {
  const queries = [
    useStatement(symbol, "income_statement", scope, "annual"),
    useStatement(symbol, "balance_sheet", scope, "annual"),
    useStatement(symbol, "cash_flow", scope, "annual"),
  ];
  const failed = queries.find((q) => q.isError);
  if (failed?.error) return <QueryError error={failed.error} title="Statements could not be loaded" />;
  const statements = queries.flatMap((q) => (q.data ? [q.data] : []));
  if (statements.length < queries.length) return <Loading label="Loading statements…" />;

  const { columns, rows } = keyFigures(statements, KEY_LINES, YEARS);
  if (!columns.length) {
    return <p className="text-sm text-muted-foreground">No annual figures yet, verified or third-party.</p>;
  }
  const currency = statements[0]?.currency ?? "";
  return (
    <div className="flex flex-col gap-1">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>{currency} millions</TableHead>
            {columns.map((c) => (
              <TableHead key={c.period_end} className="text-right">
                {c.label}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((row) => (
            <TableRow key={row.key}>
              <TableCell>{row.label}</TableCell>
              {row.cells.map((cell, i) => (
                <TableCell key={columns[i]?.period_end} className="text-right tabular-nums">
                  {cell ? <CellText cell={cell} /> : <span className="text-muted-foreground">—</span>}
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {rows.some((r) => r.cells.some((c) => c?.third_party)) ? (
        <p className="text-xs text-muted-foreground">† Third-party figure: no verified fact covers it yet.</p>
      ) : null}
    </div>
  );
}
