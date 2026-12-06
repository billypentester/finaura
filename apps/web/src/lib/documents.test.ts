import type { ExtractionSummary } from "@finura/shared-types";
import { describe, expect, it } from "vitest";

import { reviewState } from "./documents";

function extraction(overrides: Partial<ExtractionSummary> = {}): ExtractionSummary {
  return {
    job_id: "job-1",
    status: "succeeded",
    created_at: "2026-11-30T01:26:00Z",
    finished_at: "2026-11-30T01:27:00Z",
    candidate_count: 10,
    candidates: { pending_review: 0, blocked: 2, approved: 8, rejected: 0, superseded: 0 },
    ...overrides,
  };
}

describe("reviewState", () => {
  it("is not extracted without a job", () => {
    expect(reviewState(null)).toEqual({ kind: "not_extracted" });
    expect(reviewState(undefined)).toEqual({ kind: "not_extracted" });
  });

  it("follows a job in progress or failed", () => {
    expect(reviewState(extraction({ status: "queued" }))).toEqual({ kind: "extracting" });
    expect(reviewState(extraction({ status: "running" }))).toEqual({ kind: "extracting" });
    expect(reviewState(extraction({ status: "failed" }))).toEqual({ kind: "failed" });
  });

  it("waits for review while any candidate is pending, warnings or not", () => {
    const candidates = { pending_review: 3, blocked: 0, approved: 7, rejected: 0, superseded: 0 };
    expect(reviewState(extraction({ status: "succeeded_with_warnings", candidates }))).toEqual({
      kind: "awaiting_review",
      pending: 3,
    });
  });

  it("is reviewed once nothing is pending; blocked candidates cannot be approved", () => {
    expect(reviewState(extraction())).toEqual({ kind: "reviewed", approved: 8, blocked: 2 });
  });

  it("says when an extraction found nothing to review", () => {
    const candidates = { pending_review: 0, blocked: 0, approved: 0, rejected: 0, superseded: 0 };
    expect(reviewState(extraction({ candidate_count: 0, candidates }))).toEqual({ kind: "no_candidates" });
  });
});
