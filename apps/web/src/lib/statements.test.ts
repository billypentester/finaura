import { describe, expect, it } from "vitest";

import { statement } from "@/test/fixtures";

import { keyFigures } from "./statements";

const BALANCE = statement({
  statement: "balance_sheet",
  columns: [
    { label: "FY2025", period_type: "instant", period_start: null, period_end: "2025-12-31" },
    { label: "FY2023", period_type: "instant", period_start: null, period_end: "2023-12-31" },
  ],
  sections: [
    {
      title: "Assets",
      lines: [
        {
          key: "total_assets",
          label: "Total assets",
          concepts: ["total_assets"],
          emphasis: "total",
          cells: [{ value: "613298162000", unit: "monetary", fact: null, third_party: null }, null],
        },
      ],
    },
  ],
});

describe("keyFigures", () => {
  it("aligns lines from several statements on period end, latest first", () => {
    const { columns, rows } = keyFigures([statement(), BALANCE], ["revenue", "total_assets", "missing"], 2);
    expect(columns.map((c) => c.label)).toEqual(["FY2025", "FY2024"]);
    expect(rows.map((r) => r.key)).toEqual(["revenue", "total_assets"]); // unknown lines are left out
    const [revenue, assets] = rows;
    expect(revenue?.cells.map((c) => c?.value)).toEqual(["483810000000", "411250000000"]);
    expect(revenue?.cells[1]?.third_party?.source).toBe("psxterminal");
    // The balance sheet has no FY2024 column: that cell is empty, not shifted.
    expect(assets?.cells.map((c) => c?.value ?? null)).toEqual(["613298162000", null]);
  });

  it("prefers a period's label to a balance date's for the same end", () => {
    const { columns } = keyFigures([BALANCE, statement()], ["revenue"], 1);
    expect(columns[0]?.period_type).toBe("annual");
  });
});
