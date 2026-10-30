import { cleanup, fireEvent, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { routeFetch } from "@/test/fetch-router";
import { FFC, PRICES, run, statement, status } from "@/test/fixtures";
import { renderWithQueryClient } from "@/test/render";

import { AnalystChat } from "./analyst-chat";

vi.mock("next/navigation", () => ({ usePathname: () => "/" }));

function ask(text: string) {
  fireEvent.change(screen.getByLabelText("Ask the analyst"), { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
}

const resolved = () => ({ query: "FFC", status: "resolved", match_type: "symbol", company: FFC, candidates: [] });

describe("AnalystChat", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("answers an analysis from verified data without recalculating unchanged facts", async () => {
    const calls = routeFetch({
      "GET /companies/resolve": resolved,
      "GET /companies/FFC/calculation-runs/latest": (url) =>
        url.searchParams.get("scope") === "consolidated" ? status() : status({ fact_count: 0, latest_run: null }),
      "GET /companies/FFC/prices": () => PRICES,
      "GET /companies/FFC/statements/income_statement": () => statement(),
      "GET /companies/FFC/statements/balance_sheet": () => statement({ columns: [], sections: [] }),
      "GET /companies/FFC/statements/cash_flow": () => statement({ columns: [], sections: [] }),
    });
    window.HTMLElement.prototype.scrollIntoView = vi.fn();

    renderWithQueryClient(<AnalystChat />);
    ask("Analyze FFC");

    expect(await screen.findByText("Gross margin")).toBeDefined();
    expect(screen.getByText("37.50%")).toBeDefined();
    expect(await screen.findByText("PKR 561.05")).toBeDefined(); // last final close, not the intraday 563
    expect(screen.getByText("may be intraday")).toBeDefined();
    expect(await screen.findByText("483,810.0m")).toBeDefined(); // key financials, annual
    expect(calls.find((c) => c.url.pathname.endsWith("/income_statement"))?.url.searchParams.get("frequency")).toBe(
      "annual",
    );
    expect(screen.getByRole("link", { name: "Open full report" }).getAttribute("href")).toBe("/companies/FFC");
    expect(calls.find((c) => c.url.pathname.endsWith("/resolve"))?.url.searchParams.get("query")).toBe("FFC");
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("recalculates when verified facts changed since the last run", async () => {
    const calls = routeFetch({
      "GET /companies/resolve": resolved,
      "GET /companies/FFC/calculation-runs/latest": (url) =>
        url.searchParams.get("scope") === "consolidated"
          ? status({ latest_is_current: false, latest_run: run({ values: [] }) })
          : status({ fact_count: 0, latest_run: null }),
      "POST /companies/FFC/calculation-runs": () => run({ id: "run-2" }),
      "GET /companies/FFC/prices": () => PRICES,
    });
    window.HTMLElement.prototype.scrollIntoView = vi.fn();

    renderWithQueryClient(<AnalystChat />);
    ask("analyse ffc");

    expect(await screen.findByText("37.50%")).toBeDefined();
    const post = calls.find((c) => c.method === "POST");
    expect(post?.url.searchParams.get("scope")).toBe("consolidated");
  });

  it("does not guess an unknown company", async () => {
    routeFetch({
      "GET /companies/resolve": () => ({ query: "Fauji", status: "not_found", match_type: null, company: null, candidates: [] }),
      "GET /companies": () => ({ items: [FFC], total: 1, limit: 100, offset: 0 }),
    });
    window.HTMLElement.prototype.scrollIntoView = vi.fn();

    renderWithQueryClient(<AnalystChat />);
    ask("Analyze Fauji");

    expect(await screen.findByText(/No registered company matches/)).toBeDefined();
    fireEvent.click(await screen.findByRole("button", { name: "FFC" }));
    expect(screen.getAllByText("Analyze FFC").length).toBeGreaterThan(0);
  });

  it("asks the user to sign in when the session is missing", async () => {
    routeFetch({
      "GET /companies/resolve": resolved,
      "GET /companies/FFC/calculation-runs/latest": () => [401, { error: { code: "unauthenticated", message: "authentication required", request_id: null } }],
    });
    window.HTMLElement.prototype.scrollIntoView = vi.fn();

    renderWithQueryClient(<AnalystChat />);
    ask("FFC");

    expect(await screen.findByText("Sign in to see this")).toBeDefined();
    expect(screen.getByRole("link", { name: "Sign in" }).getAttribute("href")).toBe("/sign-in?next=%2F");
  });
});
