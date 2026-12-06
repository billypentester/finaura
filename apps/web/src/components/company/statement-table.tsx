"use client";

import type { Emphasis, Statement, StatementCell } from "@finura/shared-types";
import { useState } from "react";

import { FigureLegend, FigureText, Unavailable } from "@/components/evidence/figure";
import { FactProvenance, ThirdPartyProvenance } from "@/components/evidence/provenance";
import { sourceName } from "@/components/evidence/external-checks";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatDate, formatFactValue } from "@/lib/format";

const EMPHASIS: Record<Emphasis, string> = {
  item: "",
  subtotal: "font-medium",
  total: "font-semibold border-t-2 border-t-foreground/15 bg-muted/30",
};

function cellKey(line: string, column: number): string {
  return `${line}|${column}`;
}

/** A statement value; a third-party figure is italic and marked †. */
export function CellText({ cell }: { cell: StatementCell }) {
  return (
    <FigureText provisional={cell.third_party !== null} label="third-party figure">
      {formatFactValue(cell.value, cell.unit)}
    </FigureText>
  );
}

/** A statement value that can be selected for its source; a dash when there is none. */
export function CellValue({
  cell,
  selected,
  onSelect,
}: {
  cell: StatementCell | null;
  selected: boolean;
  onSelect: () => void;
}) {
  if (!cell) return <Unavailable />;
  const vendor = cell.third_party;
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      title={vendor ? `${sourceName(vendor.source)} figure, not verified` : "Verified fact"}
      className="-mx-1 rounded px-1 underline-offset-2 hover:underline focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none aria-pressed:bg-info-soft aria-pressed:ring-1 aria-pressed:ring-info/30"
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
      <Table framed>
        <TableHeader>
          <TableRow>
            <TableHead className="sticky left-0 z-10 min-w-48 bg-secondary sm:min-w-56">{statement.currency} millions</TableHead>
            {statement.columns.map((column) => (
              <TableHead key={`${column.period_type}-${column.period_end}`} className="text-right">
                <span className="flex flex-col items-end leading-tight">
                  <span className="text-foreground">{column.label}</span>
                  <span className="font-normal">{formatDate(column.period_end)}</span>
                </span>
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {statement.sections.map((section) => [
            section.title ? (
              <TableRow key={`section-${section.title}`} className="hover:bg-transparent">
                <TableCell colSpan={statement.columns.length + 1} className="eyebrow bg-muted/20 pt-4">
                  {section.title}
                </TableCell>
              </TableRow>
            ) : null,
            ...section.lines.map((line) => (
              <TableRow key={line.key} className={EMPHASIS[line.emphasis]}>
                <TableCell className="sticky left-0 z-10 bg-card">{line.label}</TableCell>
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
      <FigureLegend
        verified="Verified fact: select it for its source page"
        provisional="Third-party figure, shown where no verified fact exists; not used in calculations"
        unavailable="Not reported or not yet extracted"
      >
        <span>Per-share amounts in {statement.currency}.</span>
      </FigureLegend>
      {chosen?.fact ? <FactProvenance fact={chosen.fact} /> : null}
      {chosen?.third_party ? <ThirdPartyProvenance value={chosen.third_party} /> : null}
    </div>
  );
}
