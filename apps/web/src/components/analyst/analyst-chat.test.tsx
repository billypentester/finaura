import type { ChatAnswer, ChatEvent, ValuationRun } from "@finura/shared-types";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { routeFetch } from "@/test/fetch-router";
import { FFC, PRICES, run, statement, status } from "@/test/fixtures";
import { renderWithQueryClient } from "@/test/render";

import { AnalystChat } from "./analyst-chat";
import { ConversationProvider } from "./conversation";

function ask(text: string) {
  fireEvent.change(screen.getByLabelText("Ask the analyst"), { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
}

/** A streamed NDJSON response, as the AI analyst sends it. */
function ndjson(events: ChatEvent[]): Response {
  const body = events.map((event) => JSON.stringify(event)).join("\n") + "\n";
  return new Response(body, { headers: { "Content-Type": "application/x-ndjson" } });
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

  it("values a company at the latest price and reports the owner's latest model run", async () => {
    const valuation: ValuationRun = {
      id: "val-1",
      company_id: "ffc",
      statement_scope: "consolidated",
      valuation_version: "val-0.2.0",
      input_fingerprint: "abc",
      price_date: "2026-11-13",
      price: "569.12",
      currency: "PKR",
      price_source: "sarmaaya_price_history",
      computed_count: 1,
      blocked_count: 1,
      provisional_count: 1,
      created_by: "api:test",
      created_at: "2026-11-29T10:00:00Z",
      results: [
        {
          key: "pe_trailing",
          name: "P/E (trailing twelve months)",
          unit: "times",
          formula: "price / EPS (last 12 months)",
          status: "computed",
          period_type: "annual",
          period_start: "2025-10-01",
          period_end: "2026-09-30",
          value: "9.5400000000",
          reason_code: null,
          reason: null,
          provisional: true,
          inputs: [],
          dividends: [],
        },
        {
          key: "ev_to_ebitda",
          name: "EV / EBITDA (last fiscal year)",
          unit: "times",
          formula: "...",
          status: "blocked",
          period_type: null,
          period_start: null,
          period_end: null,
          value: null,
          reason_code: "missing_input",
          reason: "no depreciation",
          provisional: false,
          inputs: [],
          dividends: [],
        },
      ],
    };
    const calls = routeFetch({
      "GET /companies/resolve": resolved,
      "GET /companies/FFC/calculation-runs/latest": (url) =>
        url.searchParams.get("scope") === "consolidated" ? status() : status({ fact_count: 0, latest_run: null }),
      "POST /companies/FFC/valuation-runs": () => valuation,
      "GET /companies/FFC/valuation-model-runs/latest": () => ({ latest_run: null, latest_is_current: false }),
    });
    window.HTMLElement.prototype.scrollIntoView = vi.fn();

    renderWithQueryClient(<AnalystChat />);
    ask("FFC valuation");

    expect(await screen.findByText(/At PKR 569\.12, the final price on/)).toBeDefined();
    expect(screen.getByText(/P\/E \(trailing twelve months\):/).textContent).toBe("P/E (trailing twelve months): 9.54×†");
    expect(screen.getByText("blocked (no depreciation)")).toBeDefined();
    expect(screen.getByText(/they need your assumptions/)).toBeDefined();
    expect(calls.find((c) => c.method === "POST")?.url.searchParams.get("scope")).toBe("consolidated");
    expect(screen.getByRole("link", { name: "Valuation tab" }).getAttribute("href")).toBe("/companies/FFC?tab=valuation");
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

  it("explains an analysis the API could not complete", async () => {
    routeFetch({
      "GET /companies/resolve": resolved,
      "GET /companies/FFC/calculation-runs/latest": () => [500, { error: { code: "internal_error", message: "internal server error", request_id: "req-1" } }],
    });
    window.HTMLElement.prototype.scrollIntoView = vi.fn();

    renderWithQueryClient(<AnalystChat />);
    ask("FFC");

    expect(await screen.findByText("The analysis could not be completed")).toBeDefined();
    expect(screen.getByText("Request req-1")).toBeDefined();
  });

  it("sends questions to the AI analyst, about the company named or discussed last", async () => {
    const answer = (question: string): ChatAnswer => ({
      symbol: "FFC",
      statement_scope: "consolidated",
      question,
      answer: "Revenue was PKR 483,807.6m in FY2025 [3p]; it grew 17.64%.",
      model: "ollama/qwen3:4b",
      truncated: false,
      unsupported_figures: ["17.64"],
      figure_checks: [
        {
          figure: "17.64%",
          issue: "unsupported",
          message: "17.64% is not in Finura's data for FFC.",
          expected: [],
        },
      ],
      brief_version: "brief-0.2.0",
      brief_generated_at: "2026-11-29T10:00:00Z",
      facts: "Revenue: FY2025 483,807.6 [3p]",
      disclaimer: "Research data, not investment advice.",
    });
    const calls = routeFetch({
      "GET /companies": () => ({ items: [FFC], total: 1, limit: 100, offset: 0 }),
      "GET /companies/resolve": resolved,
      "POST /companies/FFC/chat": (_, init) =>
        ndjson([
          { type: "thinking", text: "The facts give revenue." },
          { type: "answer", text: "Revenue was PKR 483,807.6m in FY2025 [3p]; " },
          { type: "answer", text: "it grew 17.64%." },
          { type: "done", answer: answer(JSON.parse(String(init?.body)).question) },
        ]),
    });
    window.HTMLElement.prototype.scrollIntoView = vi.fn();

    renderWithQueryClient(<AnalystChat />);
    await waitFor(() => expect(calls.some((c) => c.url.pathname.endsWith("/companies"))).toBe(true));
    ask("What is ffc's outlook?");

    expect(await screen.findByText("Figures Finura could not check")).toBeDefined();
    expect(screen.getByText(/it grew 17\.64%/)).toBeDefined();
    expect(screen.getByText("Reasoning (4 words)")).toBeDefined();
    expect(screen.getByText(/Written by ollama\/qwen3:4b from FFC's consolidated brief/)).toBeDefined();

    ask("And what are the risks?");
    await waitFor(() => expect(calls.filter((c) => c.method === "POST")).toHaveLength(2));
    const bodies = calls.filter((c) => c.method === "POST").map((c) => JSON.parse(String(c.init?.body)));
    expect(bodies).toEqual([{ question: "What is ffc's outlook?" }, { question: "And what are the risks?" }]);
  });

  it("lists figures attached to the wrong line, and figures copied from the question", async () => {
    const answer: ChatAnswer = {
      symbol: "FFC",
      statement_scope: "consolidated",
      question: "Is 420 fair for FFC?",
      answer: "Price to book is 9.69x; a fair value of 420 is not in the facts.",
      model: "gemini/gemini-3.1-flash-lite",
      truncated: false,
      unsupported_figures: [],
      figure_checks: [
        {
          figure: "9.69x",
          issue: "wrong_metric",
          message:
            "9.69x is not the price to book. In the facts it is FFC, P/E (trailing twelve months), 12 months to 2026-03-31: 9.69x.",
          expected: ["FFC, P/E (trailing twelve months), 12 months to 2026-03-31: 9.69x"],
        },
        {
          figure: "420",
          issue: "from_question",
          message: "420 comes from the question, not from Finura's data; it was not checked.",
          expected: [],
        },
      ],
      brief_version: "brief-0.5.0",
      brief_generated_at: "2026-12-05T10:00:00Z",
      facts: "- P/E (trailing twelve months), 12 months to 2026-03-31: 9.69x",
      disclaimer: "Research data, not investment advice.",
    };
    const calls = routeFetch({
      "GET /companies": () => ({ items: [FFC], total: 1, limit: 100, offset: 0 }),
      "GET /companies/resolve": resolved,
      "POST /companies/FFC/chat": () => ndjson([{ type: "done", answer }]),
    });
    window.HTMLElement.prototype.scrollIntoView = vi.fn();

    renderWithQueryClient(<AnalystChat />);
    await waitFor(() => expect(calls.some((c) => c.url.pathname.endsWith("/companies"))).toBe(true));
    ask("Is 420 fair for FFC?");

    expect(await screen.findByText("Figures that may be attached to the wrong line")).toBeDefined();
    expect(screen.getByText(/9\.69x is not the price to book/)).toBeDefined();
    expect(screen.getByText(/From your question, not checked against Finura's data: 420\./)).toBeDefined();
    expect(screen.queryByText("Figures Finura could not check")).toBeNull();
  });

  it("shows what the analyst wrote before it failed, and why", async () => {
    const calls = routeFetch({
      "GET /companies": () => ({ items: [FFC], total: 1, limit: 100, offset: 0 }),
      "GET /companies/resolve": resolved,
      "POST /companies/FFC/chat": () =>
        ndjson([
          { type: "answer", text: "Revenue was" },
          { type: "error", error: { code: "llm_unavailable", message: "Ollama (qwen3:4b) did not respond in time", request_id: "req-9" } },
        ]),
    });
    window.HTMLElement.prototype.scrollIntoView = vi.fn();

    renderWithQueryClient(<AnalystChat />);
    await waitFor(() => expect(calls.some((c) => c.url.pathname.endsWith("/companies"))).toBe(true));
    ask("What is the outlook for FFC?");

    expect(await screen.findByText("The analyst could not answer")).toBeDefined();
    expect(screen.getByText("Ollama (qwen3:4b) did not respond in time")).toBeDefined();
    expect(screen.getByText("Revenue was")).toBeDefined();
  });

  it("asks which company a question is about when none is known", async () => {
    const calls = routeFetch({ "GET /companies": () => ({ items: [FFC], total: 1, limit: 100, offset: 0 }) });
    window.HTMLElement.prototype.scrollIntoView = vi.fn();

    renderWithQueryClient(<AnalystChat />);
    ask("What are the risks?");

    expect(await screen.findByText(/Which company is this about/)).toBeDefined();
    fireEvent.click(await screen.findByRole("button", { name: "FFC" }));
    expect(screen.getByText("What are the risks? (FFC)")).toBeDefined();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("sends a question that names no company to the company the chat was opened for", async () => {
    const calls = routeFetch({
      "GET /companies": () => ({ items: [FFC], total: 1, limit: 100, offset: 0 }),
      "GET /companies/resolve": resolved,
      "POST /companies/FFC/chat": () => ndjson([{ type: "answer", text: "Partial" }]),
    });
    window.HTMLElement.prototype.scrollIntoView = vi.fn();

    renderWithQueryClient(<AnalystChat initialFocus="FFC" />);
    expect(await screen.findByText("What would you like to know about FFC?")).toBeDefined();
    ask("What are the risks?");

    expect(await screen.findByText("Partial")).toBeDefined();
    expect(screen.queryByText(/Which company is this about/)).toBeNull();
    expect(calls.find((c) => c.url.pathname.endsWith("/resolve"))?.url.searchParams.get("query")).toBe("FFC");
  });

  it("keeps the conversation when the chat is left and opened again", () => {
    routeFetch({ "GET /companies": () => ({ items: [FFC], total: 1, limit: 100, offset: 0 }) });
    window.HTMLElement.prototype.scrollIntoView = vi.fn();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    // The provider stays mounted (as the workspace layout does) while the chat comes and goes.
    const page = (shown: boolean) => (
      <QueryClientProvider client={client}>
        <ConversationProvider>{shown ? <AnalystChat /> : <p>Elsewhere</p>}</ConversationProvider>
      </QueryClientProvider>
    );

    const { rerender } = render(page(true));
    ask("help");
    expect(screen.getByRole("button", { name: "New conversation" })).toBeDefined();

    rerender(page(false));
    expect(screen.getByText("Elsewhere")).toBeDefined();
    rerender(page(true));
    expect(screen.getByText("help")).toBeDefined();

    fireEvent.click(screen.getByRole("button", { name: "New conversation" }));
    expect(screen.getByText("What would you like to research?")).toBeDefined();
  });
});
