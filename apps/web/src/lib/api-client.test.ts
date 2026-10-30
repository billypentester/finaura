import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, apiGet, apiPost, isUnauthenticated } from "./api-client";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

async function captureError(promise: Promise<unknown>): Promise<ApiError> {
  const error = await promise.then(
    () => undefined,
    (reason: unknown) => reason,
  );
  expect(error).toBeInstanceOf(ApiError);
  return error as ApiError;
}

describe("apiGet", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("returns the parsed body on success", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ status: "ok", version: "0.1.0" }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(apiGet("/health")).resolves.toEqual({ status: "ok", version: "0.1.0" });
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/backend/health",
      expect.objectContaining({ method: "GET", headers: { Accept: "application/json" } }),
    );
  });

  it("surfaces the API's structured error", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        jsonResponse(
          { error: { code: "not_found", message: "company not found", request_id: "req-1" } },
          404,
        ),
      ),
    );

    const error = await captureError(apiGet("/companies/NOPE"));
    expect(error.code).toBe("not_found");
    expect(error.message).toBe("company not found");
    expect(error.status).toBe(404);
    expect(error.requestId).toBe("req-1");
  });

  it("reports an unexpected non-JSON error response", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("<html>Bad gateway</html>", { status: 502 })));

    const error = await captureError(apiGet("/health"));
    expect(error.code).toBe("unexpected_response");
    expect(error.status).toBe(502);
  });

  it("reports an invalid successful response", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("not json", { status: 200 })));

    const error = await captureError(apiGet("/health"));
    expect(error.code).toBe("invalid_response");
  });

  it("reports a network failure without leaking internals", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("fetch failed: ECONNREFUSED")));

    const error = await captureError(apiGet("/health"));
    expect(error.code).toBe("network_error");
    expect(error.status).toBeNull();
    expect(error.message).not.toContain("ECONNREFUSED");
  });

  it("reports a timeout", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new DOMException("The operation timed out.", "TimeoutError")),
    );

    const error = await captureError(apiGet("/health", { timeoutMs: 5 }));
    expect(error.code).toBe("timeout");
  });
});

describe("query parameters and bodies", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("encodes parameters and leaves out undefined ones", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ items: [] }));
    vi.stubGlobal("fetch", fetchMock);

    await apiGet("/documents", { params: { company: undefined, limit: 100, q: "a&b" } });
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/backend/documents?limit=100&q=a%26b");
  });

  it("sends JSON bodies with a content type", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ id: "c1" }));
    vi.stubGlobal("fetch", fetchMock);

    await apiPost("/candidate-facts/c1/approve", { body: { note: "checked" } });
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/backend/candidate-facts/c1/approve",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ note: "checked" }),
        headers: { Accept: "application/json", "Content-Type": "application/json" },
      }),
    );
  });

  it("sends forms as multipart without overriding the boundary", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ id: "d1" }));
    vi.stubGlobal("fetch", fetchMock);
    const form = new FormData();
    form.set("title", "Q3 report");

    await apiPost("/documents", { body: form });
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit;
    expect(init.body).toBe(form);
    expect(init.headers).toEqual({ Accept: "application/json" });
  });

  it("identifies a missing session", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        jsonResponse({ error: { code: "unauthenticated", message: "authentication required", request_id: null } }, 401),
      ),
    );

    const error = await captureError(apiGet("/me"));
    expect(isUnauthenticated(error)).toBe(true);
    expect(isUnauthenticated(new Error("other"))).toBe(false);
  });
});
