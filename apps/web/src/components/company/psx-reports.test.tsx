import type { PsxReportFetch, PsxReportList } from "@finura/shared-types";
import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { routeFetch } from "@/test/fetch-router";
import { renderWithQueryClient } from "@/test/render";

import { PsxReports } from "./psx-reports";

const PDF = "https://dps.psx.com.pk/download/document/";

function announcement(reference: string, title: string) {
  return { reference, title, posted_on: "2026-10-29", period_end: "2026-09-30", pdf_url: `${PDF}${reference}.pdf` };
}

const LIST: PsxReportList = {
  symbol: "OGDC",
  source: "owner market database (Sarmaaya-sourced)",
  items: [
    { announcement: announcement("275829", "Results for the period ended March 31 2026"), document_id: "doc-1" },
    { announcement: announcement("287865", "Results for the quarter ended September 30, 2026"), document_id: null },
  ],
};

describe("PsxReports", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("reads the announcements only when asked, and marks which reports are stored", async () => {
    const calls = routeFetch({ "GET /companies/OGDC/reports": () => LIST });
    renderWithQueryClient(<PsxReports symbol="OGDC" />);
    expect(calls).toHaveLength(0);

    fireEvent.click(screen.getByRole("button", { name: "Find new reports" }));

    expect(await screen.findByText("stored")).toBeDefined();
    expect(screen.getByText("new")).toBeDefined();
    expect(screen.getByRole("button", { name: "Download and extract 1 new report" })).toBeDefined();
  });

  it("downloads the new reports and shows what happened to each", async () => {
    const result: PsxReportFetch = {
      symbol: "OGDC",
      items: [
        {
          announcement: LIST.items[1]!.announcement,
          outcome: "registered",
          document_id: "doc-2",
          job_id: "job-2",
          message: null,
        },
      ],
    };
    const calls = routeFetch({
      "GET /companies/OGDC/reports": () => LIST,
      "POST /companies/OGDC/reports/fetch": () => result,
    });
    renderWithQueryClient(<PsxReports symbol="OGDC" />);
    fireEvent.click(screen.getByRole("button", { name: "Find new reports" }));
    fireEvent.click(await screen.findByRole("button", { name: "Download and extract 1 new report" }));

    expect(await screen.findByText("Registered")).toBeDefined();
    expect(
      screen.getAllByRole("link", { name: LIST.items[1]!.announcement.title }).some(
        (link) => link.getAttribute("href") === "/documents/doc-2",
      ),
    ).toBe(true);
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
  });

  it("shows why the announcements could not be read", async () => {
    routeFetch({
      "GET /companies/OGDC/reports": () => [
        502,
        {
          error: {
            code: "market_database_unavailable",
            message: "the market database is not configured",
            request_id: null,
          },
        },
      ],
    });
    renderWithQueryClient(<PsxReports symbol="OGDC" />);
    fireEvent.click(screen.getByRole("button", { name: "Find new reports" }));
    expect(await screen.findByRole("alert")).toBeDefined();
    expect(screen.getByRole("alert").textContent).toContain("not configured");
  });
});
