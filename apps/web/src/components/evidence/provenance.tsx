import type { FinancialFact, ThirdPartyValue } from "@finura/shared-types";
import { TriangleAlert } from "lucide-react";
import Link from "next/link";

import { formatDate, formatDateTime, formatDecimal, formatFactValue, formatPeriod, humanize } from "@/lib/format";

import { ExternalCheckList, sourceName } from "./external-checks";

/** Where a verified fact came from: the page, the printed value and every step to the stored one. */
export function FactProvenance({ fact }: { fact: FinancialFact }) {
  const href = fact.page_number
    ? `/documents/${fact.source_document_id}?page=${fact.page_number}`
    : `/documents/${fact.source_document_id}`;
  const verified = fact.verification_history.findLast((event) => event.to_status === "verified");
  return (
    <section aria-label="Fact provenance" className="flex flex-col gap-2 rounded-lg border bg-muted/30 p-3 text-sm">
      <h4 className="font-medium">
        {fact.original_label} · {formatPeriod(fact.period_type, fact.period_end)}
      </h4>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
        <dt className="text-muted-foreground">Status</dt>
        <dd>Verified fact, {humanize(fact.statement_scope)} statements</dd>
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
            Source document{fact.page_number ? `, page ${fact.page_number}` : ""}
          </Link>
        </dd>
        <dt className="text-muted-foreground">Extraction</dt>
        <dd>{humanize(fact.extraction_method)}</dd>
        {verified ? (
          <>
            <dt className="text-muted-foreground">Verified by</dt>
            <dd>
              <span className="font-mono text-xs">{verified.actor}</span>, {formatDateTime(verified.created_at)}
            </dd>
          </>
        ) : null}
      </dl>
      {verified ? <p className="text-muted-foreground">{verified.reason}</p> : null}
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

/** A third-party figure shown where no verified fact exists, and why to read it with care. */
export function ThirdPartyProvenance({ value }: { value: ThirdPartyValue }) {
  return (
    <section
      aria-label="Third-party figure"
      className="flex flex-col gap-2 rounded-lg border border-dashed bg-muted/30 p-3 text-sm"
    >
      <h4 className="font-medium">
        {value.source_label} · {value.fiscal_label}
      </h4>
      <p className="text-muted-foreground">
        Not verified: no reviewed figure from the company&apos;s own reports covers this line and period
        yet, so the vendor&apos;s figure is shown instead.
      </p>
      {value.scope_confirmed ? null : (
        <p className="flex items-start gap-1.5 text-amber-900 dark:text-amber-200">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
          Whether this vendor reports consolidated or unconsolidated figures for the company is not
          confirmed yet. It becomes evident once some of the company&apos;s figures are verified.
        </p>
      )}
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
        <dt className="text-muted-foreground">Source</dt>
        <dd>
          <a href={value.source_url} target="_blank" rel="noreferrer" className="underline underline-offset-2">
            {sourceName(value.source)}
          </a>
          , retrieved {formatDateTime(value.retrieved_at)}
        </dd>
        <dt className="text-muted-foreground">Value</dt>
        <dd className="tabular-nums">
          {value.currency} {formatFactValue(value.value, value.unit)}
        </dd>
        <dt className="text-muted-foreground">Rounded to</dt>
        <dd className="tabular-nums">
          {/* In rupees: a vendor's precision (often PKR 1,000) would read as 0.0m in millions. */}
          {value.unit === "monetary"
            ? `${value.currency} ${formatDecimal(value.precision, 4)}`
            : formatFactValue(value.precision, value.unit)}
        </dd>
        <dt className="text-muted-foreground">Period</dt>
        <dd>
          {value.period_start ? `${formatDate(value.period_start)} to ` : "As at "}
          {formatDate(value.period_end)}
        </dd>
      </dl>
      {value.note ? <p className="text-muted-foreground">{value.note}</p> : null}
    </section>
  );
}
