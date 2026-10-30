"use client";

import type {
  BatchDecision,
  PeriodType,
  ReviewBatch,
  ReviewBatchCreate,
  StatementScope,
  StatementType,
} from "@finura/shared-types";
import { useMutation } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";

import { errorMessage } from "@/components/query-error";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { apiPost } from "@/lib/api-client";
import { formatDateTime, formatPeriod, humanize } from "@/lib/format";

import { useReviewInvalidation } from "./candidate-item";

const STATEMENT_TYPES: StatementType[] = ["profit_or_loss", "comprehensive_income", "financial_position", "cash_flows"];
const DECISIONS: BatchDecision[] = ["approve", "reject"];
const SCOPES: StatementScope[] = ["consolidated", "unconsolidated"];
const PERIOD_TYPES: PeriodType[] = ["quarter", "year_to_date", "annual", "instant"];

/** What accepting a warning code brings into an approval batch. */
const WARNING_HELP: Record<string, string> = {
  scope_inferred: "statements without a scope in their heading, read as unconsolidated",
  subtotal_inferred: "totals printed without a label, named by arithmetic",
  reconciliation_failed: "values in a total that does not reconcile (read the message first)",
  ocr_value: "values read by OCR from a scan",
  nil_value: "dashes read as zero",
  fiscal_year_mismatch: "cumulative periods not starting at the fiscal year start",
};

function pick<T extends string>(options: readonly T[], value: string): T | undefined {
  return options.find((o) => o === value);
}

/** How many previewed items fall in each statement, scope and period. */
function Breakdown({ batch }: { batch: ReviewBatch }) {
  const groups = new Map<string, number>();
  for (const item of batch.items) {
    const key = [
      item.statement_type ? humanize(item.statement_type) : "Unknown statement",
      item.statement_scope ?? "unknown scope",
      formatPeriod(item.period_type, item.period_end),
    ].join(" · ");
    groups.set(key, (groups.get(key) ?? 0) + 1);
  }
  return (
    <ul className="flex flex-col gap-0.5 rounded-lg border p-3 text-sm">
      {[...groups.entries()].sort().map(([key, count]) => (
        <li key={key} className="flex justify-between gap-4">
          <span>{key}</span>
          <span className="tabular-nums">{count}</span>
        </li>
      ))}
    </ul>
  );
}

function Preview({ batch, jobId, onDone }: { batch: ReviewBatch; jobId: string; onDone: () => void }) {
  const [note, setNote] = useState("");
  const [confirmCount, setConfirmCount] = useState("");
  const invalidate = useReviewInvalidation(jobId);
  const apply = useMutation({
    mutationFn: () =>
      apiPost<ReviewBatch>(`/review-batches/${batch.id}/apply`, {
        body: { note, confirm_item_count: Number(confirmCount) },
        timeoutMs: 60_000,
      }),
    onSuccess: async () => {
      await invalidate();
      onDone();
    },
  });
  const cancel = useMutation({
    mutationFn: () => apiPost<ReviewBatch>(`/review-batches/${batch.id}/cancel`),
    onSuccess: onDone,
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    apply.mutate();
  }

  if (batch.item_count === 0) {
    return (
      <div className="flex flex-col items-start gap-2 text-sm">
        <p>No eligible candidates match these filters.</p>
        <Button size="sm" variant="ghost" onClick={() => cancel.mutate()}>
          Close
        </Button>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm">
        <strong>
          {humanize(batch.decision)} {batch.item_count} candidates
        </strong>
        . Nothing has been decided yet. This preview expires {formatDateTime(batch.expires_at)}.
        {batch.acknowledged_warnings.length ? ` Accepted warnings: ${batch.acknowledged_warnings.join(", ")}.` : ""}
      </p>
      <Breakdown batch={batch} />
      <div className="max-h-80 overflow-y-auto rounded-lg border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Page</TableHead>
              <TableHead>Line item</TableHead>
              <TableHead>Concept</TableHead>
              <TableHead>Period</TableHead>
              <TableHead className="text-right">Value</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {batch.items.map((item) => (
              <TableRow key={item.candidate_id}>
                <TableCell>{item.page_number ?? "—"}</TableCell>
                <TableCell>
                  {item.original_label}
                  {item.issue_codes.map((code) => (
                    <Badge key={code} variant="outline" className="ml-1">
                      {code}
                    </Badge>
                  ))}
                </TableCell>
                <TableCell className="font-mono text-xs">{item.concept ?? "—"}</TableCell>
                <TableCell>{formatPeriod(item.period_type, item.period_end)}</TableCell>
                <TableCell className="text-right tabular-nums">{item.original_value}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
      <form onSubmit={submit} className="flex flex-col gap-2">
        <Label htmlFor="batch-note">Review note (what you checked)</Label>
        <Textarea id="batch-note" value={note} onChange={(e) => setNote(e.target.value)} required maxLength={2000} />
        <Label htmlFor="batch-count">Type the number of candidates ({batch.item_count}) to confirm</Label>
        <Input
          id="batch-count"
          inputMode="numeric"
          value={confirmCount}
          onChange={(e) => setConfirmCount(e.target.value)}
          className="w-32"
          autoComplete="off"
        />
        <div className="flex gap-2">
          <Button
            type="submit"
            variant={batch.decision === "approve" ? "default" : "destructive"}
            disabled={apply.isPending || !note.trim() || confirmCount !== String(batch.item_count)}
          >
            {humanize(batch.decision)} all {batch.item_count}
          </Button>
          <Button type="button" variant="ghost" onClick={() => cancel.mutate()} disabled={apply.isPending}>
            Cancel preview
          </Button>
        </div>
        {apply.isError ? (
          <p role="alert" className="text-sm text-destructive">
            {errorMessage(apply.error)}
          </p>
        ) : null}
        {cancel.isError ? (
          <p role="alert" className="text-sm text-destructive">
            {errorMessage(cancel.error)}
          </p>
        ) : null}
      </form>
    </div>
  );
}

/**
 * Preview a filtered set of candidates from this document, then confirm one
 * decision for all of them. Each item still goes through the single-candidate
 * rules on the server, all or nothing.
 */
export function BatchReview({
  jobId,
  documentId,
  companySymbol,
  warningCodes,
}: {
  jobId: string;
  documentId: string;
  companySymbol: string;
  warningCodes: string[];
}) {
  const [decision, setDecision] = useState<BatchDecision>("approve");
  const [statementType, setStatementType] = useState<StatementType | undefined>();
  const [scope, setScope] = useState<StatementScope | undefined>();
  const [periodType, setPeriodType] = useState<PeriodType | undefined>();
  const [periodEnd, setPeriodEnd] = useState("");
  const [concept, setConcept] = useState("");
  const [acknowledged, setAcknowledged] = useState<string[]>([]);
  const [batch, setBatch] = useState<ReviewBatch | null>(null);

  const preview = useMutation({
    mutationFn: (body: ReviewBatchCreate) => apiPost<ReviewBatch>("/review-batches", { body, timeoutMs: 60_000 }),
    onSuccess: setBatch,
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    preview.mutate({
      company_symbol: companySymbol,
      decision,
      filters: {
        document_id: documentId,
        statement_type: statementType ?? null,
        statement_scope: scope ?? null,
        period_type: periodType ?? null,
        period_end: periodEnd || null,
        concept: concept.trim() || null,
      },
      acknowledge_warnings: decision === "approve" ? acknowledged : [],
    });
  }

  if (batch) return <Preview batch={batch} jobId={jobId} onDone={() => setBatch(null)} />;

  return (
    <form onSubmit={submit} className="flex flex-col gap-3">
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1.5 text-sm">
          Decision
          <NativeSelect value={decision} onChange={(e) => setDecision(pick(DECISIONS, e.target.value) ?? "approve")}>
            {DECISIONS.map((d) => (
              <option key={d} value={d}>
                {humanize(d)}
              </option>
            ))}
          </NativeSelect>
        </label>
        <label className="flex flex-col gap-1.5 text-sm">
          Statement
          <NativeSelect value={statementType ?? ""} onChange={(e) => setStatementType(pick(STATEMENT_TYPES, e.target.value))}>
            <option value="">Any</option>
            {STATEMENT_TYPES.map((t) => (
              <option key={t} value={t}>
                {humanize(t)}
              </option>
            ))}
          </NativeSelect>
        </label>
        <label className="flex flex-col gap-1.5 text-sm">
          Scope
          <NativeSelect value={scope ?? ""} onChange={(e) => setScope(pick(SCOPES, e.target.value))}>
            <option value="">Any</option>
            {SCOPES.map((s) => (
              <option key={s} value={s}>
                {humanize(s)}
              </option>
            ))}
          </NativeSelect>
        </label>
        <label className="flex flex-col gap-1.5 text-sm">
          Period type
          <NativeSelect value={periodType ?? ""} onChange={(e) => setPeriodType(pick(PERIOD_TYPES, e.target.value))}>
            <option value="">Any</option>
            {PERIOD_TYPES.map((p) => (
              <option key={p} value={p}>
                {humanize(p)}
              </option>
            ))}
          </NativeSelect>
        </label>
        <label className="flex flex-col gap-1.5 text-sm">
          Period end
          <Input type="date" value={periodEnd} onChange={(e) => setPeriodEnd(e.target.value)} className="w-40" />
        </label>
        <label className="flex flex-col gap-1.5 text-sm">
          Concept
          <Input value={concept} onChange={(e) => setConcept(e.target.value)} maxLength={128} placeholder="revenue" className="w-40" />
        </label>
      </div>
      {decision === "approve" && warningCodes.length ? (
        <fieldset className="flex flex-col gap-1.5 text-sm">
          <legend className="mb-1">Warnings to accept (none by default; candidates with other warnings are left out)</legend>
          <div className="flex flex-wrap gap-3">
            {warningCodes.map((code) => (
              <Label key={code} className="font-normal">
                <input
                  type="checkbox"
                  checked={acknowledged.includes(code)}
                  onChange={(e) =>
                    setAcknowledged((current) =>
                      e.target.checked ? [...current, code] : current.filter((c) => c !== code),
                    )
                  }
                />
                <code className="font-mono text-xs">{code}</code>
                {WARNING_HELP[code] ? (
                  <span className="text-muted-foreground">({WARNING_HELP[code]})</span>
                ) : null}
              </Label>
            ))}
          </div>
        </fieldset>
      ) : null}
      <div>
        <Button type="submit" variant="outline" disabled={preview.isPending}>
          {preview.isPending ? "Preparing preview…" : "Preview batch"}
        </Button>
      </div>
      {preview.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {errorMessage(preview.error)}
        </p>
      ) : null}
    </form>
  );
}
