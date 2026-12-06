import type { ExtractionSummary } from "@finura/shared-types";

/**
 * Where a document stands, from its latest extraction: whether it has been
 * read, and whether its candidate facts still wait for a reviewer. (A
 * document's own evidence status is set at registration and does not follow
 * review, so it is not used here.)
 */
export type ReviewState =
  | { kind: "not_extracted" }
  | { kind: "extracting" }
  | { kind: "failed" }
  | { kind: "no_candidates" }
  | { kind: "awaiting_review"; pending: number }
  | { kind: "reviewed"; approved: number; blocked: number };

export type ReviewKind = ReviewState["kind"];

export const REVIEW_KINDS: { kind: ReviewKind; label: string }[] = [
  { kind: "awaiting_review", label: "Awaiting review" },
  { kind: "reviewed", label: "Reviewed" },
  { kind: "no_candidates", label: "No candidates" },
  { kind: "extracting", label: "Extracting" },
  { kind: "failed", label: "Extraction failed" },
  { kind: "not_extracted", label: "Not extracted" },
];

export function reviewState(extraction: ExtractionSummary | null | undefined): ReviewState {
  if (!extraction) return { kind: "not_extracted" };
  switch (extraction.status) {
    case "queued":
    case "running":
      return { kind: "extracting" };
    case "failed":
      return { kind: "failed" };
    case "succeeded":
    case "succeeded_with_warnings": {
      const { pending_review, approved, blocked } = extraction.candidates;
      if (pending_review > 0) return { kind: "awaiting_review", pending: pending_review };
      if (extraction.candidate_count === 0) return { kind: "no_candidates" };
      return { kind: "reviewed", approved, blocked };
    }
  }
}
