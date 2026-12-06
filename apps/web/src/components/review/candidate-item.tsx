"use client";

import type { AutoApproval, Candidate, CandidateIssue } from "@finura/shared-types";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, X } from "lucide-react";
import Link from "next/link";
import { type FormEvent, useState } from "react";

import { ExternalCheckBadges, ExternalCheckList } from "@/components/evidence/external-checks";
import { errorMessage } from "@/components/query-error";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { apiPost } from "@/lib/api-client";
import { formatDateTime, formatDecimal, formatMoney, formatPeriod, humanize } from "@/lib/format";

function IssueBadge({ issue }: { issue: CandidateIssue }) {
  return (
    <Badge variant={issue.severity === "error" ? "destructive" : "warning"} title={issue.message}>
      {issue.code}
    </Badge>
  );
}

export function useReviewInvalidation(jobId: string) {
  const queryClient = useQueryClient();
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["job", jobId] }),
      queryClient.invalidateQueries({ queryKey: ["document"] }),
      // Document lists show each document's review progress.
      queryClient.invalidateQueries({ queryKey: ["documents"] }),
      // Approvals change verified facts, and with them every calculation.
      queryClient.invalidateQueries({ queryKey: ["company"] }),
    ]);
}

function Decision({ candidate }: { candidate: Candidate }) {
  const [mode, setMode] = useState<"approve" | "reject" | null>(null);
  const [text, setText] = useState("");
  const [acknowledged, setAcknowledged] = useState(false);
  const invalidate = useReviewInvalidation(candidate.job_id);
  const errors = candidate.issues.filter((i) => i.severity === "error");
  const warnings = candidate.issues.filter((i) => i.severity === "warning");

  const mutation = useMutation({
    mutationFn: () =>
      mode === "approve"
        ? apiPost<Candidate>(`/candidate-facts/${candidate.id}/approve`, {
            body: { note: text, acknowledge_warnings: acknowledged },
          })
        : apiPost<Candidate>(`/candidate-facts/${candidate.id}/reject`, { body: { reason: text } }),
    onSuccess: invalidate,
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    mutation.mutate();
  }

  if (mode === null) {
    return (
      <div className="flex flex-wrap gap-2">
        <Button size="sm" onClick={() => setMode("approve")} disabled={errors.length > 0}>
          <Check data-icon="inline-start" />
          Approve
        </Button>
        <Button size="sm" variant="outline" onClick={() => setMode("reject")}>
          <X data-icon="inline-start" />
          Reject
        </Button>
        {errors.length ? (
          <span className="text-xs text-muted-foreground">Errors block approval.</span>
        ) : null}
      </div>
    );
  }

  const needsAcknowledgement = mode === "approve" && warnings.length > 0 && !acknowledged;
  return (
    <form onSubmit={submit} className="flex flex-col gap-2">
      <Label htmlFor={`text-${candidate.id}`}>
        {mode === "approve" ? "Review note (what you checked)" : "Reason for rejecting"}
      </Label>
      <Textarea
        id={`text-${candidate.id}`}
        value={text}
        onChange={(e) => setText(e.target.value)}
        required
        maxLength={2000}
      />
      {mode === "approve" && warnings.length ? (
        <Label className="font-normal">
          <input type="checkbox" checked={acknowledged} onChange={(e) => setAcknowledged(e.target.checked)} />
          I have checked the {warnings.length === 1 ? "warning" : `${warnings.length} warnings`} above against the
          source page.
        </Label>
      ) : null}
      <div className="flex gap-2">
        <Button
          type="submit"
          size="sm"
          variant={mode === "approve" ? "default" : "destructive"}
          disabled={mutation.isPending || !text.trim() || needsAcknowledgement}
        >
          {mode === "approve" ? "Approve as verified fact" : "Reject"}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={() => setMode(null)} disabled={mutation.isPending}>
          Cancel
        </Button>
      </div>
      {mutation.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {errorMessage(mutation.error)}
        </p>
      ) : null}
    </form>
  );
}

/** Why the corroboration policy did, or did not, approve a pending value on its own. */
function AutoApprovalAssessment({ assessment }: { assessment: AutoApproval }) {
  return (
    <section aria-label="Automatic approval" className="flex flex-col gap-1">
      <h4 className="font-medium">Automatic approval ({assessment.policy})</h4>
      <p className="text-muted-foreground">
        {assessment.eligible
          ? "Another official document confirms this value; the policy approves it on its next run."
          : "Not approved automatically:"}
      </p>
      {assessment.reasons.length ? (
        <ul className="list-disc pl-5">
          {assessment.reasons.map((reason) => (
            <li key={`${reason.code}-${reason.message}`}>{reason.message}</li>
          ))}
        </ul>
      ) : null}
      {assessment.corroborations.length ? (
        <>
          <p className="text-muted-foreground">Corroborated by:</p>
          <ul className="list-disc pl-5 text-muted-foreground">
            {assessment.corroborations.map((corroboration) => (
              <li key={corroboration.message}>{corroboration.message}</li>
            ))}
          </ul>
        </>
      ) : null}
    </section>
  );
}

function normalized(candidate: Candidate): string {
  if (candidate.normalized_value === null) return "not normalized";
  return candidate.unit === "monetary"
    ? formatMoney(candidate.normalized_value, candidate.currency)
    : formatDecimal(candidate.normalized_value, 4);
}

export function CandidateItem({ candidate }: { candidate: Candidate }) {
  const pageHref = candidate.page_number
    ? `/documents/${candidate.document_id}?page=${candidate.page_number}`
    : `/documents/${candidate.document_id}`;
  return (
    <details className="group px-4 py-2.5 open:bg-muted/30">
      <summary className="flex cursor-pointer list-none flex-wrap items-baseline justify-between gap-x-4 gap-y-1 rounded focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none">
        <span className="flex min-w-0 flex-wrap items-baseline gap-x-2">
          <span aria-hidden className="text-muted-foreground transition-transform group-open:rotate-90">›</span>
          <span className="text-xs text-muted-foreground tabular-nums">p. {candidate.page_number ?? "—"}</span>
          <span className="font-medium">{candidate.original_label}</span>
          <span className="text-xs text-muted-foreground">
            {candidate.concept ?? "unmapped"} · {formatPeriod(candidate.period_type, candidate.period_end)}
            {candidate.statement_scope ? ` · ${candidate.statement_scope}` : ""}
          </span>
        </span>
        <span className="flex flex-wrap items-center gap-1.5">
          <span className="font-medium tabular-nums">{candidate.original_value}</span>
          <span className="text-xs text-muted-foreground tabular-nums">→ {normalized(candidate)}</span>
          {candidate.issues.map((issue) => (
            <IssueBadge key={issue.code} issue={issue} />
          ))}
          <ExternalCheckBadges checks={candidate.external_checks} />
        </span>
      </summary>
      <div className="mt-3 flex flex-col gap-3 border-t pt-3 text-sm">
        <pre className="overflow-x-auto rounded-md border bg-card p-3 font-mono text-xs whitespace-pre-wrap">
          {candidate.line_text}
        </pre>
        <dl className="grid grid-cols-1 gap-x-4 gap-y-1 sm:grid-cols-[auto_1fr]">
          <dt className="text-muted-foreground">Column</dt>
          <dd>{candidate.column_header || "—"}</dd>
          <dt className="text-muted-foreground">Table</dt>
          <dd>{candidate.table_reference ?? "—"}</dd>
          <dt className="text-muted-foreground">Mapping</dt>
          <dd>
            {candidate.concept ?? "unmapped"}
            {candidate.mapping_method ? ` (${candidate.mapping_method})` : ""}
          </dd>
          <dt className="text-muted-foreground">Extraction</dt>
          <dd>
            {humanize(candidate.extraction_method)}
            {candidate.extraction_confidence ? `, confidence ${formatDecimal(candidate.extraction_confidence, 2)}` : ""}
          </dd>
          <dt className="text-muted-foreground">Source</dt>
          <dd>
            <Link href={pageHref} className="underline underline-offset-2">
              Open the page text
            </Link>
          </dd>
        </dl>
        {candidate.transformation.length ? (
          <ol className="list-decimal pl-5 text-muted-foreground">
            {candidate.transformation.map((step) => (
              <li key={`${step.operation}-${step.description}`}>{step.description}</li>
            ))}
          </ol>
        ) : null}
        {candidate.issues.length ? (
          <ul className="flex flex-col gap-1">
            {candidate.issues.map((issue) => (
              <li key={issue.code} className={issue.severity === "error" ? "text-destructive" : "text-warning"}>
                <strong>{humanize(issue.severity)}</strong> ({issue.code}): {issue.message}
              </li>
            ))}
          </ul>
        ) : null}
        <section aria-label="Third-party sources" className="flex flex-col gap-1">
          <h4 className="font-medium">Third-party sources</h4>
          <ExternalCheckList checks={candidate.external_checks} />
        </section>
        {candidate.auto_approval ? <AutoApprovalAssessment assessment={candidate.auto_approval} /> : null}
        {candidate.review_events.length ? (
          <ul className="flex flex-col gap-1 text-muted-foreground">
            {candidate.review_events.map((event) => (
              <li key={`${event.created_at}-${event.action}`}>
                {humanize(event.action)} by {event.actor}, {formatDateTime(event.created_at)}
                {event.note ? `: ${event.note}` : ""}
              </li>
            ))}
          </ul>
        ) : null}
        {candidate.status === "pending_review" ? <Decision candidate={candidate} /> : null}
      </div>
    </details>
  );
}
