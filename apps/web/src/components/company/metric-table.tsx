"use client";

import type { MetricTable as MetricTableData, MetricValue } from "@finura/shared-types";
import { cn } from "cn";
import Link from "next/link";
import { useState } from "react";

import { sourceName } from "@/components/evidence/external-checks";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatDate, formatDecimal, formatMetric, formatPeriod, humanize } from "@/lib/format";

interface MetricInput {
  concept: string;
  value: string;
  period_type: string;
  period_end: string;
  document_ids: string[];
  pages: number[];
  derived_from: string | null;
  third_party_sources: string[];
}

/** What a metric or valuation value is built from; both carry these fields. */
type Explained = Pick<MetricValue, "formula" | "reason" | "provisional" | "inputs">;

/** The API types inputs loosely (JSON objects); keep only well-formed ones. */
function readInputs(value: Explained): MetricInput[] {
  return value.inputs.flatMap((raw) => {
    const { concept, value: amount, period_type, period_end, document_ids, pages, derived_from, third_party_sources } =
      raw;
    if (typeof concept !== "string" || typeof amount !== "string" || typeof period_end !== "string") {
      return [];
    }
    return [
      {
        concept,
        value: amount,
        period_type: typeof period_type === "string" ? period_type : "",
        period_end,
        document_ids: Array.isArray(document_ids) ? document_ids.filter((d) => typeof d === "string") : [],
        pages: Array.isArray(pages) ? pages.filter((p) => typeof p === "number") : [],
        derived_from: typeof derived_from === "string" ? derived_from : null,
        third_party_sources: Array.isArray(third_party_sources)
          ? third_party_sources.filter((s) => typeof s === "string")
          : [],
      },
    ];
  });
}

function InputSources({ input }: { input: MetricInput }) {
  const [document] = input.document_ids;
  if (!document) return null;
  if (input.document_ids.length > 1) {
    return (
      <span className="text-muted-foreground">
        {input.document_ids.length} documents, pages {input.pages.join(", ")}
      </span>
    );
  }
  return (
    <span className="flex flex-wrap gap-1.5">
      {input.pages.map((page) => (
        <Link key={page} href={`/documents/${document}?page=${page}`} className="underline underline-offset-2">
          p. {page}
        </Link>
      ))}
    </span>
  );
}

export function MetricValueDetails({ value }: { value: Explained }) {
  const inputs = readInputs(value);
  return (
    <div className="flex flex-col gap-2 text-sm">
      <p>
        <span className="text-muted-foreground">Formula: </span>
        <code className="font-mono text-xs">{value.formula}</code>
      </p>
      {value.reason ? <p className="text-muted-foreground">{value.reason}</p> : null}
      {value.provisional ? (
        <p className="text-muted-foreground">
          Provisional: a third-party figure stands in for a missing verified fact. It becomes verified once the
          company&apos;s reports supply the fact.
        </p>
      ) : null}
      {inputs.length ? (
        <ul className="flex flex-col gap-1">
          {inputs.map((input) => (
            <li
              key={`${input.concept}-${input.period_end}-${input.period_type}`}
              className="flex flex-wrap items-baseline gap-x-3 gap-y-1"
            >
              <span className="font-medium">{humanize(input.concept)}</span>
              <span className="tabular-nums">{formatDecimal(input.value)}</span>
              <span className="text-muted-foreground">
                {formatPeriod(null, input.period_end)}
                {input.derived_from ? ` · derived: ${input.derived_from}` : ""}
              </span>
              <InputSources input={input} />
              {input.third_party_sources.length ? (
                <span className="text-muted-foreground italic">
                  third-party: {input.third_party_sources.map(sourceName).join(", ")}
                </span>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

function cellText(value: MetricValue): string {
  if (value.status === "computed" && value.value !== null) {
    return formatMetric(value.value, value.unit, value.currency);
  }
  return value.status === "not_applicable" ? "n/a" : "blocked";
}

function MetricCell({
  value,
  selected,
  onSelect,
}: {
  value: MetricValue | null;
  selected: boolean;
  onSelect: () => void;
}) {
  if (!value) return <span className="text-muted-foreground">—</span>;
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      title={value.provisional ? "Provisional: uses a third-party figure" : (value.reason ?? value.formula)}
      className={cn(
        "rounded px-1 underline-offset-2 hover:underline aria-pressed:bg-muted",
        value.status !== "computed" && "text-xs text-muted-foreground",
        value.provisional && "text-muted-foreground italic",
      )}
    >
      {cellText(value)}
      {value.provisional ? <sup aria-label="provisional, third-party">†</sup> : null}
    </button>
  );
}

/**
 * Every metric Finura defines, by fiscal period: the same rows for every
 * company. Blocked cells name what is missing; provisional values (a
 * third-party figure standing in for a missing fact) are italic and marked †.
 * Select a value for its formula and inputs.
 */
export function MetricTable({ table }: { table: MetricTableData }) {
  const [selected, setSelected] = useState<string | null>(null);
  const values = new Map<string, MetricValue | null>(
    table.categories.flatMap((category) =>
      category.rows.flatMap((row) => row.cells.map((cell, i) => [`${row.key}|${i}`, cell] as const)),
    ),
  );
  const chosen = selected ? values.get(selected) : null;

  return (
    <div className="flex flex-col gap-3">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead className="min-w-56">Metric</TableHead>
            {table.columns.map((column) => (
              <TableHead key={column.period_end} className="text-right">
                <span className="flex flex-col items-end leading-tight">
                  <span>{column.label}</span>
                  <span className="text-xs font-normal text-muted-foreground">{formatDate(column.period_end)}</span>
                </span>
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {table.categories.map((category) => [
            <TableRow key={`category-${category.category}`} className="hover:bg-transparent">
              <TableCell colSpan={table.columns.length + 1} className="pt-4 text-xs font-medium uppercase text-muted-foreground">
                {humanize(category.category)}
              </TableCell>
            </TableRow>,
            ...category.rows.map((row) => (
              <TableRow key={row.key}>
                <TableCell title={row.reason ?? row.formula}>
                  {row.name}
                  {row.reason && !table.columns.length ? (
                    <span className="block text-xs text-muted-foreground">{row.reason}</span>
                  ) : null}
                </TableCell>
                {row.cells.map((cell, i) => {
                  const key = `${row.key}|${i}`;
                  return (
                    <TableCell key={key} className="text-right tabular-nums">
                      <MetricCell
                        value={cell}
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
        Calculated from verified facts. † Provisional: a third-party figure stands in for a missing fact. Margins
        and returns are for the period shown and are not annualized. — No value for that period.
      </p>
      {chosen ? (
        <section aria-label="Metric details" className="flex flex-col gap-1 rounded-lg border bg-muted/30 p-3">
          <h4 className="text-sm font-medium">
            {chosen.name} · {formatPeriod(chosen.period_type, chosen.period_end)}
          </h4>
          <MetricValueDetails value={chosen} />
        </section>
      ) : null}
    </div>
  );
}
