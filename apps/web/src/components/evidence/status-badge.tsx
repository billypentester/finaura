import type { CandidateStatus, ExtractionSummary, JobStatus, SourceDocument } from "@finura/shared-types";

import { Badge } from "@/components/ui/badge";
import { reviewState } from "@/lib/documents";
import { humanize } from "@/lib/format";

type Variant = "positive" | "warning" | "info" | "destructive" | "muted" | "outline";

/*
 * Three separate lifecycles, kept visually apart:
 * ingestion (how a document entered Finura), processing (its extraction jobs)
 * and review (whether its candidate facts have been decided).
 */

const JOB: Record<JobStatus, Variant> = {
  queued: "info",
  running: "info",
  succeeded: "positive",
  succeeded_with_warnings: "warning",
  failed: "destructive",
};

const CANDIDATE: Record<CandidateStatus, Variant> = {
  pending_review: "info",
  blocked: "destructive",
  approved: "positive",
  rejected: "muted",
  superseded: "muted",
};

const ORIGIN: Record<SourceDocument["origin"], { label: string; variant: Variant }> = {
  retrieved: { label: "Retrieved", variant: "outline" },
  uploaded: { label: "Uploaded", variant: "outline" },
  fixture: { label: "Fixture", variant: "warning" },
};

export function JobBadge({ status }: { status: JobStatus }) {
  return <Badge variant={JOB[status]}>{humanize(status)}</Badge>;
}

export function CandidateStatusBadge({ status }: { status: CandidateStatus }) {
  return <Badge variant={CANDIDATE[status]}>{humanize(status)}</Badge>;
}

export function OriginBadge({ origin }: { origin: SourceDocument["origin"] }) {
  const { label, variant } = ORIGIN[origin];
  return <Badge variant={variant}>{label}</Badge>;
}

/** Where review of a document's latest extraction stands. */
export function ReviewBadge({ extraction }: { extraction: ExtractionSummary | null | undefined }) {
  const state = reviewState(extraction);
  switch (state.kind) {
    case "not_extracted":
      return <Badge variant="muted">Not extracted</Badge>;
    case "extracting":
      return <Badge variant="info">Extracting</Badge>;
    case "failed":
      return <Badge variant="destructive">Extraction failed</Badge>;
    case "no_candidates":
      return <Badge variant="muted">No candidates</Badge>;
    case "awaiting_review":
      return <Badge variant="info">{state.pending} awaiting review</Badge>;
    case "reviewed":
      return <Badge variant="positive">Reviewed · {state.approved} approved</Badge>;
  }
}
