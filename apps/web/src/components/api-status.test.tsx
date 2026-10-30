import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { NETWORK_ERROR_MESSAGE } from "@/lib/api-client";

import { ApiStatus } from "./api-status";

function renderWithQueryClient() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ApiStatus />
    </QueryClientProvider>,
  );
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status });
}

describe("ApiStatus", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("shows connected when the API and database are ready", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse({ status: "ok", database: "ok" })));

    renderWithQueryClient();

    expect(screen.getByText("Checking…")).toBeDefined();
    expect(await screen.findByText("Connected")).toBeDefined();
  });

  it("explains a database outage reported by the readiness check", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(jsonResponse({ status: "unavailable", database: "unavailable" }, 503)),
    );

    renderWithQueryClient();

    expect(await screen.findByText("Unavailable")).toBeDefined();
    expect(screen.getByText("The API is running but cannot reach its database.")).toBeDefined();
  });

  it("shows an unreachable API", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("fetch failed")));

    renderWithQueryClient();

    expect(await screen.findByText("Unavailable")).toBeDefined();
    expect(screen.getByText(NETWORK_ERROR_MESSAGE)).toBeDefined();
  });
});
