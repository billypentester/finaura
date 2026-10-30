"use client";

import type { Emphasis, Statement, StatementCell } from "@finura/shared-types";
import { cn } from "cn";
import { useState } from "react";

import { FactProvenance, ThirdPartyProvenance } from "@/components/evidence/provenance";
import { sourceName } from "@/components/evidence/external-checks";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatDate, formatFactValue } from "@/lib/format";

const EMPHASIS: Record<Emphasis, string> = {
  item: "",
  subtotal: "font-medium",
  total: "font-semibold border-t-2",
};

function cellKey(line: string, column: number): string {
  return `${line}|${column}`;
}

/** A statement value; a third-party figure is italic and marked †. */
export function CellText({ cell }: { cell: StatementCell }) {
  return (
    <span className={cn(cell.third_party && "text-muted-foreground italic")}>
      {formatFactValue(cell.value, cell.unit)}
      {cell.third_party ? <sup aria-label="third-party figure">†</sup> : null}
    </span>
  );
}

function CellValue({
  cell,
  selected,
  onSelect,
}: {
  cell: StatementCell | null;
  selected: boolean;
  onSelect: () => void;
}) {
  if (!cell) return <span className="text-muted-foreground">—</span>;
  const vendor = cell.third_party;
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      title={vendor ? `${sourceName(vendor.source)} figure, not verified` : "Verified fact"}
      className="rounded px-1 underline-offset-2 hover:underline aria-pressed:bg-muted"
    >
      <CellText cell={cell} />
    </button>
  );
}

/**
 * A statement in the standard template: the same lines for every company,
 * periods as columns. Verified facts are plain; third-party figures standing
 * in for missing facts are italic and marked †. Select a value for its source.
 */
export function StatementTable({ statement }: { statement: Statement }) {
  const [selected, setSelected] = useState<string | null>(null);
  const cells = new Map(
    statement.sections.flatMap((section) =>
      section.lines.flatMap((line) => line.cells.map((cell, i) => [cellKey(line.key, i), cell] as const)),
    ),
  );
  const chosen = selected ? cells.get(selected) : null;

  if (!statement.columns.length) {
    return (
      <p className="text-sm text-muted-foreground">
        No figures for these periods yet: neither verified facts nor third-party data.
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-3">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead className="min-w-56">{statement.currency} millions</TableHead>
            {statement.columns.map((column) => (
              <TableHead key={`${column.period_type}-${column.period_end}`} className="text-right">
                <span className="flex flex-col items-end leading-tight">
                  <span>{column.label}</span>
                  <span className="text-xs font-normal text-muted-foreground">{formatDate(column.period_end)}</span>
                </span>
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {statement.sections.map((section) => [
            section.title ? (
              <TableRow key={`section-${section.title}`} className="hover:bg-transparent">
                <TableCell colSpan={statement.columns.length + 1} className="pt-4 text-xs font-medium uppercase text-muted-foreground">
                  {section.title}
                </TableCell>
              </TableRow>
            ) : null,
            ...section.lines.map((line) => (
              <TableRow key={line.key} className={EMPHASIS[line.emphasis]}>
                <TableCell>{line.label}</TableCell>
                {line.cells.map((cell, i) => {
                  const key = cellKey(line.key, i);
                  return (
                    <TableCell key={key} className="text-right tabular-nums">
                      <CellValue
                        cell={cell}
                        selected={selected === key}
                        onSelect={() => setSelected(selected === key ? null : key)}
                      />
                    </TableCell>
                  );
                })}
              </TableRow>
            )),
          ])}
        </TableBody>
      </Table>
      <p className="text-xs text-muted-foreground">
        Per-share amounts in {statement.currency}. † Third-party figure, shown where no verified fact
        exists; not used in calculations. — Not reported or not yet extracted.
      </p>
      {chosen?.fact ? <FactProvenance fact={chosen.fact} /> : null}
      {chosen?.third_party ? <ThirdPartyProvenance value={chosen.third_party} /> : null}
    </div>
  );
}
