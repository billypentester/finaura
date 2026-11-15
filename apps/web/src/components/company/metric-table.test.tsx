import type { MetricTable as MetricTableData } from "@finura/shared-types";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { GROSS_MARGIN } from "@/test/fixtures";

import { MetricTable } from "./metric-table";

const PROVISIONAL = {
  ...GROSS_MARGIN,
  period_start: "2026-04-01",
  period_end: "2026-06-30",
  value: "0.4000000000",
  provisional: true,
  inputs: [
    {
      concept: "gross_profit",
      value: "400",
      period_type: "quarter",
      period_end: "2026-06-30",
      document_ids: ["doc-1"],
      pages: [3],
      derived_from: null,
      observation_ids: [],
      third_party_sources: [],
    },
    {
      concept: "revenue",
      value: "1000",
      period_type: "quarter",
      period_end: "2026-06-30",
      document_ids: [],
      pages: [],
      derived_from: null,
      observation_ids: ["obs-1"],
      third_party_sources: ["psxterminal"],
    },
  ],
};

const TABLE: MetricTableData = {
  symbol: "FFC",
  statement_scope: "consolidated",
  frequency: "quarterly",
  fact_count: 40,
  latest_run: null,
  latest_is_current: true,
  columns: [
    { label: "FY2026 Q3", period_type: "quarter", period_start: "2026-07-01", period_end: "2026-09-30" },
    { label: "FY2026 Q2", period_type: "quarter", period_start: "2026-04-01", period_end: "2026-06-30" },
  ],
  categories: [
    {
      category: "profitability",
      rows: [
        {
          key: "gross_margin",
          name: "Gross margin",
          unit: "ratio",
          formula: "gross_profit / revenue",
          cells: [GROSS_MARGIN, PROVISIONAL],
          reason: null,
        },
      ],
    },
  ],
};

describe("MetricTable", () => {
  afterEach(cleanup);

  it("marks provisional values and names the third-party input", () => {
    render(<MetricTable table={TABLE} />);
    const [verified, provisional] = screen.getAllByRole("button");
    expect(verified!.textContent).not.toContain("†");
    expect(provisional!.textContent).toContain("†");
    expect(provisional!.getAttribute("title")).toBe("Provisional: uses a third-party figure");

    fireEvent.click(provisional!);
    const details = screen.getByRole("region", { name: "Metric details" });
    expect(details.textContent).toContain("Provisional: a third-party figure stands in");
    expect(details.textContent).toContain("third-party: PSX Terminal");
    expect(screen.getByRole("link", { name: "p. 3" }).getAttribute("href")).toBe("/documents/doc-1?page=3");
  });
});
