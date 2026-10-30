"use client";

import type { FactUnit, FinancialFact, SourceDocument, StatementType } from "@finura/shared-types";
import Link from "next/link";
import { useState } from "react";

import { ExternalCheckList } from "@/components/evidence/external-checks";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatDecimal, formatMoney, formatPeriod, humanize } from "@/lib/format";

const STATEMENT_ORDER: StatementType[] = [
  "profit_or_loss",
  "comprehensive_income",
  "financial_position",
  "cash_flows",
  "changes_in_equity",
  "notes",
  "other_disclosure",
];

export function formatFactValue(value: string, unit: FactUnit): string {
  switch (unit) {
    case "monetary":
      return formatMoney(value, null);
    case "monetary_per_share":
      return formatDecimal(value, 2, 2);
    case "percent":
      return `${formatDecimal(value, 2)}%`;
    default:
      return formatDecimal(value, 4);
  }
}

function periodKey(fact: FinancialFact): string {
  return `${fact.period_end}|${fact.period_type}`;
}

function FactProvenance({ fact, document }: { fact: FinancialFact; document: SourceDocument | undefined }) {
  const href = fact.page_number
    ? `/documents/${fact.source_document_id}?page=${fact.page_number}`
    : `/documents/${fact.source_document_id}`;
  return (
    <section aria-label="Fact provenance" className="flex flex-col gap-2 rounded-lg border bg-muted/30 p-3 text-sm">
      <h4 className="font-medium">
        {fact.original_label} · {formatPeriod(fact.period_type, fact.period_end)}
      </h4>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
        <dt className="text-muted-foreground">Reported</dt>
        <dd className="tabular-nums">
          {fact.original_value} × {formatDecimal(fact.original_scale)}
        </dd>
        <dt className="text-muted-foreground">Normalized</dt>
        <dd className="tabular-nums">
          {fact.currency} {formatDecimal(fact.normalized_value)}
        </dd>
        <dt className="text-muted-foreground">Concept</dt>
        <dd className="font-mono text-xs">{fact.concept}</dd>
        <dt className="text-muted-foreground">Source</dt>
        <dd>
          <Link href={href} className="underline underline-offset-2">
            {document?.title ?? "Source document"}
            {fact.page_number ? `, page ${fact.page_number}` : ""}
          </Link>
        </dd>
        <dt className="text-muted-foreground">Extraction</dt>
        <dd>{humanize(fact.extraction_method)}</dd>
      </dl>
      <div className="flex flex-col gap-1">
        <h5 className="font-medium">Third-party sources</h5>
        <ExternalCheckList checks={fact.external_checks} />
      </div>
      {fact.transformation.length ? (
        <ol className="list-decimal pl-5 text-muted-foreground">
          {fact.transformation.map((step) => (
            <li key={`${step.operation}-${step.description}`}>{step.description}</li>
          ))}
        </ol>
      ) : null}
    </section>
  );
}

/** Verified facts as statements: one table per statement, periods as columns. */
export function FactsTable({ facts, documents }: { facts: FinancialFact[]; documents: SourceDocument[] }) {
  const [selected, setSelected] = useState<FinancialFact | null>(null);
  const documentsById = new Map(documents.map((d) => [d.id, d]));
  const statements = STATEMENT_ORDER.filter((s) => facts.some((f) => f.statement_type === s));

  return (
    <div className="flex flex-col gap-6">
      <p className="text-xs text-muted-foreground">
        Monetary values in millions of the reporting currency. Select a value to see where it came from.
      </p>
      {statements.map((statement) => {
        const rows = facts.filter((f) => f.statement_type === statement);
        const periods = [...new Map(rows.map((f) => [periodKey(f), f])).values()].sort(
          (a, b) => b.period_end.localeCompare(a.period_end) || a.period_type.localeCompare(b.period_type),
        );
        const concepts = [...new Map(rows.map((f) => [f.concept, f.original_label])).entries()];
        const cell = new Map(rows.map((f) => [`${f.concept}|${periodKey(f)}`, f]));
        return (
          <section key={statement} className="flex flex-col gap-2">
            <h3 className="font-medium">{humanize(statement)}</h3>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="min-w-48">Line item</TableHead>
                  {periods.map((p) => (
                    <TableHead key={periodKey(p)} className="text-right">
                      {formatPeriod(p.period_type, p.period_end)}
                    </TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                {concepts.map(([concept, label]) => (
                  <TableRow key={concept}>
                    <TableCell>{label}</TableCell>
                    {periods.map((p) => {
                      const fact = cell.get(`${concept}|${periodKey(p)}`);
                      return (
                        <TableCell key={periodKey(p)} className="text-right tabular-nums">
                          {fact ? (
                            <button
                              type="button"
                              onClick={() => setSelected(fact)}
                              aria-pressed={selected?.id === fact.id}
                              className="rounded px-1 underline-offset-2 hover:underline aria-pressed:bg-muted"
                            >
                              {formatFactValue(fact.normalized_value, fact.unit)}
                            </button>
                          ) : (
                            <span className="text-muted-foreground">—</span>
                          )}
                        </TableCell>
                      );
                    })}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {selected?.statement_type === statement ? (
              <FactProvenance fact={selected} document={documentsById.get(selected.source_document_id)} />
            ) : null}
          </section>
        );
      })}
    </div>
  );
}
