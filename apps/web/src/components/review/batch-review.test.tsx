import type { ReviewBatch } from "@finura/shared-types";
import { cleanup, fireEvent, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { routeFetch } from "@/test/fetch-router";
import { renderWithQueryClient } from "@/test/render";

import { BatchReview } from "./batch-review";

function item(position: number, scope: "consolidated" | "unconsolidated", statement: "profit_or_loss" | "cash_flows") {
  return {
    position,
    candidate_id: `c${position}`,
    status: "pending_review" as const,
    document_id: "doc-1",
    page_number: 8,
    original_label: "Revenue",
    original_value: "1,000",
    concept: "revenue",
    normalized_value: "1000000",
    currency: "PKR",
    statement_type: statement,
    statement_scope: scope,
    period_type: "quarter" as const,
    period_start: "2026-01-01",
    period_end: "2026-03-31",
    issue_codes: [],
  };
}

const BATCH: ReviewBatch = {
  id: "batch-1",
  company_id: "c-ffc",
  decision: "approve",
  status: "previewed",
  filters: { document_id: "doc-1" },
  acknowledged_warnings: [],
  item_count: 3,
  fingerprint: "f",
  created_by: "api:bilal",
  created_at: "2026-10-30T09:00:00Z",
  expires_at: "2026-10-30T09:30:00Z",
  applied_by: null,
  applied_at: null,
  note: null,
  items: [item(1, "consolidated", "profit_or_loss"), item(2, "unconsolidated", "profit_or_loss"), item(3, "unconsolidated", "profit_or_loss")],
};

describe("BatchReview", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("explains warning codes and sends the chosen filters", async () => {
    const calls = routeFetch({ "POST /review-batches": () => BATCH });
    renderWithQueryClient(
      <BatchReview jobId="job-1" documentId="doc-1" companySymbol="FFC" warningCodes={["scope_inferred", "subtotal_inferred"]} />,
    );
    expect(screen.getByText(/read as unconsolidated/)).toBeDefined();

    fireEvent.change(screen.getByLabelText("Scope"), { target: { value: "consolidated" } });
    fireEvent.click(screen.getByRole("checkbox", { name: /subtotal_inferred/ }));
    fireEvent.click(screen.getByRole("button", { name: "Preview batch" }));

    expect(await screen.findByText("Profit or loss · unconsolidated · Quarter to 31 Mar 2026")).toBeDefined();
    const body = JSON.parse(String(calls[0]?.init?.body));
    expect(body.filters).toMatchObject({ document_id: "doc-1", statement_scope: "consolidated" });
    expect(body.acknowledge_warnings).toEqual(["subtotal_inferred"]);
  });

  it("shows how the previewed items break down before anything is applied", async () => {
    routeFetch({ "POST /review-batches": () => BATCH });
    renderWithQueryClient(<BatchReview jobId="job-1" documentId="doc-1" companySymbol="FFC" warningCodes={[]} />);
    fireEvent.click(screen.getByRole("button", { name: "Preview batch" }));

    const unconsolidated = await screen.findByText("Profit or loss · unconsolidated · Quarter to 31 Mar 2026");
    expect(unconsolidated.nextElementSibling?.textContent).toBe("2");
    const apply = screen.getByRole("button", { name: "Approve all 3" });
    expect(apply.hasAttribute("disabled")).toBe(true); // note and typed count still missing
  });
});
