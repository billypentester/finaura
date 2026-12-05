import type { Candidate } from "@finura/shared-types";
import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { routeFetch } from "@/test/fetch-router";
import { renderWithQueryClient } from "@/test/render";

import { CandidateItem } from "./candidate-item";

function candidate(overrides: Partial<Candidate> = {}): Candidate {
  return {
    id: "cand-1",
    job_id: "job-1",
    document_id: "doc-1",
    company_id: "c-ffc",
    status: "pending_review",
    page_number: 4,
    table_reference: "Statement of financial position",
    line_text: "Total assets 613,298,162",
    column_header: "Sep 30, 2026",
    note_reference: null,
    original_label: "Total assets",
    original_value: "613,298,162",
    extraction_method: "pdf_text",
    extraction_confidence: null,
    concept: "total_assets",
    mapping_method: "exact",
    original_scale: "1000",
    normalized_value: "613298162000",
    currency: "PKR",
    unit: "monetary",
    period_start: null,
    period_end: "2026-09-30",
    period_type: "instant",
    statement_type: "financial_position",
    statement_scope: "consolidated",
    transformation: [],
    issues: [],
    approved_fact_id: null,
    reviewed_by: null,
    reviewed_at: null,
    review_note: null,
    review_events: [],
    external_checks: [],
    ...overrides,
  };
}

const WARNING = { code: "label_ambiguous", severity: "warning", message: "Check the label." } as const;
const ERROR = { code: "period_unknown", severity: "error", message: "No period." } as const;

describe("CandidateItem", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("shows the evidence and links to the source page", () => {
    renderWithQueryClient(<CandidateItem candidate={candidate()} />);
    expect(screen.getByText("PKR 613,298.2m", { exact: false })).toBeDefined();
    expect(screen.getByRole("link", { name: "Open the page text" }).getAttribute("href")).toBe("/documents/doc-1?page=4");
  });

  it("requires a note and an explicit acknowledgement of warnings before approving", async () => {
    const calls = routeFetch({ "POST /candidate-facts/cand-1/approve": () => candidate({ status: "approved" }) });
    renderWithQueryClient(<CandidateItem candidate={candidate({ issues: [WARNING] })} />);

    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    const submit = screen.getByRole("button", { name: "Approve as verified fact" });
    expect(submit.hasAttribute("disabled")).toBe(true);

    fireEvent.change(screen.getByLabelText(/Review note/), { target: { value: "Matches page 4" } });
    expect(submit.hasAttribute("disabled")).toBe(true); // warning not yet acknowledged

    fireEvent.click(screen.getByRole("checkbox"));
    expect(submit.hasAttribute("disabled")).toBe(false);
    fireEvent.click(submit);

    await waitFor(() => expect(calls).toHaveLength(1));
    expect(JSON.parse(String(calls[0]?.init?.body))).toEqual({ note: "Matches page 4", acknowledge_warnings: true });
  });

  it("shows what third-party sources report for the same item", () => {
    const check = {
      source: "stockanalysis",
      attribution: "Financial data: Stock Analysis",
      label: "Total equity",
      fiscal_label: "FY2026 Q1",
      precision: "1000000",
      retrieved_at: "2026-10-30T10:00:00Z",
      source_url: "https://stockanalysis.com/quote/psx/FFC/financials/",
    };
    renderWithQueryClient(
      <CandidateItem
        candidate={candidate({
          external_checks: [
            { ...check, value: "613298000000", status: "agrees", difference: "162000", note: null },
            {
              ...check,
              source: "scstrade",
              value: "613300000000",
              status: "differs",
              difference: "-1838000",
              note: "Vendor definition differs.",
            },
          ],
        })}
      />,
    );
    expect(screen.getByTitle("Stock Analysis agrees")).toBeDefined();
    expect(screen.getByTitle("SCS Trade differs")).toBeDefined();
    expect(screen.getByText("Vendor definition differs.")).toBeDefined();
    expect(screen.getByText("(ours − theirs: PKR -1.8m)")).toBeDefined();
  });

  it("explains why the corroboration policy left a value for a person", () => {
    renderWithQueryClient(
      <CandidateItem
        candidate={candidate({
          auto_approval: {
            policy: "corroboration-v1",
            eligible: false,
            corroborations: [{ code: "same_value", message: "the same value in 'H1 report' page 6" }],
            reasons: [{ code: "manual_warnings", message: "has warnings a person must check: scope_inferred" }],
          },
        })}
      />,
    );
    const section = screen.getByRole("region", { name: "Automatic approval" });
    expect(section.textContent).toContain("Not approved automatically:");
    expect(section.textContent).toContain("has warnings a person must check: scope_inferred");
    expect(section.textContent).toContain("the same value in 'H1 report' page 6");
  });

  it("says when the corroboration policy will approve a value", () => {
    renderWithQueryClient(
      <CandidateItem
        candidate={candidate({
          auto_approval: {
            policy: "corroboration-v1",
            eligible: true,
            corroborations: [{ code: "same_value", message: "the same value in 'H1 report' page 6" }],
            reasons: [],
          },
        })}
      />,
    );
    expect(screen.getByText(/the policy approves it on its next run/)).toBeDefined();
  });

  it("never offers approval for a candidate with errors", () => {
    renderWithQueryClient(<CandidateItem candidate={candidate({ issues: [ERROR] })} />);
    expect(screen.getByRole("button", { name: "Approve" }).hasAttribute("disabled")).toBe(true);
    expect(screen.getByText("Errors block approval.")).toBeDefined();
  });

  it("rejects with a reason", async () => {
    const calls = routeFetch({ "POST /candidate-facts/cand-1/reject": () => candidate({ status: "rejected" }) });
    renderWithQueryClient(<CandidateItem candidate={candidate()} />);

    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    fireEvent.change(screen.getByLabelText("Reason for rejecting"), { target: { value: "Wrong column" } });
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));

    await waitFor(() => expect(calls).toHaveLength(1));
    expect(JSON.parse(String(calls[0]?.init?.body))).toEqual({ reason: "Wrong column" });
  });

  it("offers no decisions once decided", () => {
    renderWithQueryClient(<CandidateItem candidate={candidate({ status: "approved" })} />);
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
  });
});
