"use client";

import type { CalculationRun, MetricValue } from "@finura/shared-types";
import Link from "next/link";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Label } from "@/components/ui/label";
import { formatDecimal, formatMetric, formatPeriod, humanize } from "@/lib/format";

interface MetricInput {
  concept: string;
  value: string;
  period_type: string;
  period_end: string;
  document_ids: string[];
  pages: number[];
  derived_from: string | null;
}

/** The API types inputs loosely (JSON objects); keep only well-formed ones. */
function readInputs(value: MetricValue): MetricInput[] {
  return value.inputs.flatMap((raw) => {
    const { concept, value: amount, period_type, period_end, document_ids, pages, derived_from } = raw;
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

export function MetricValueDetails({ value }: { value: MetricValue }) {
  const inputs = readInputs(value);
  return (
    <div className="flex flex-col gap-2 text-sm">
      <p>
        <span className="text-muted-foreground">Formula: </span>
        <code className="font-mono text-xs">{value.formula}</code>
      </p>
      {value.reason ? <p className="text-muted-foreground">{value.reason}</p> : null}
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
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

function StatusBadge({ value }: { value: MetricValue }) {
  if (value.status === "computed") return null;
  return (
    <Badge variant={value.status === "blocked" ? "outline" : "secondary"}>
      {value.status === "blocked" ? "Blocked" : "Not applicable"}
    </Badge>
  );
}

const CATEGORY_ORDER = ["profitability", "balance_sheet", "cash_flow", "growth"];

/** Every value of a calculation run, grouped by category, with formula and sources on demand. */
export function MetricList({ run }: { run: CalculationRun }) {
  const [showBlocked, setShowBlocked] = useState(false);
  const shown = run.values.filter((v) => showBlocked || v.status === "computed");
  const categories = [...new Set(run.values.map((v) => v.category))].sort(
    (a, b) => CATEGORY_ORDER.indexOf(a) - CATEGORY_ORDER.indexOf(b),
  );

  return (
    <div className="flex flex-col gap-4">
      <Label className="w-fit font-normal">
        <input type="checkbox" checked={showBlocked} onChange={(e) => setShowBlocked(e.target.checked)} />
        Show blocked and not applicable metrics ({run.blocked_count + run.values.filter((v) => v.status === "not_applicable").length})
      </Label>
      {categories.map((category) => {
        const values = shown.filter((v) => v.category === category);
        if (!values.length) return null;
        return (
          <section key={category} className="flex flex-col gap-1">
            <h3 className="text-sm font-medium">{humanize(category)}</h3>
            <ul className="divide-y rounded-lg border">
              {values.map((value) => (
                <li key={`${value.metric_key}-${value.period_type}-${value.period_end}`}>
                  <details className="group px-3 py-2">
                    <summary className="flex cursor-pointer list-none flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                      <span className="flex items-baseline gap-2">
                        <span className="font-medium">{value.name}</span>
                        <span className="text-xs text-muted-foreground">
                          {formatPeriod(value.period_type, value.period_end)}
                        </span>
                      </span>
                      <span className="flex items-center gap-2 tabular-nums">
                        {value.value !== null ? formatMetric(value.value, value.unit, value.currency) : null}
                        <StatusBadge value={value} />
                      </span>
                    </summary>
                    <div className="mt-2 border-t pt-2">
                      <MetricValueDetails value={value} />
                    </div>
                  </details>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
      {!shown.length ? (
        <p className="text-sm text-muted-foreground">No metric could be computed from the verified facts.</p>
      ) : null}
    </div>
  );
}
