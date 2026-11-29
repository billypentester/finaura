import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, apiGet, apiPost, apiPostStream } from "./api-client";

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
});

/** A response whose body arrives in the given pieces. */
function streamed(...pieces: string[]): Response {
  const encoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const piece of pieces) controller.enqueue(encoder.encode(piece));
      controller.close();
    },
  });
  return new Response(body, { headers: { "Content-Type": "application/x-ndjson" } });
}

async function collect<T>(stream: AsyncGenerator<T>): Promise<T[]> {
  const found: T[] = [];
  for await (const item of stream) found.push(item);
  return found;
}

describe("apiPostStream", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("yields each line as it arrives, whatever the chunking", async () => {
    const fetchMock = vi.fn().mockResolvedValue(streamed('{"n":1}\n{"n"', ":2}\n\n", '{"n":3}'));
    vi.stubGlobal("fetch", fetchMock);

    await expect(collect(apiPostStream("/companies/FFC/chat", { body: { question: "?" } }))).resolves.toEqual([
      { n: 1 },
      { n: 2 },
      { n: 3 },
    ]);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/backend/companies/FFC/chat",
      expect.objectContaining({ method: "POST", body: '{"question":"?"}' }),
    );
  });

  it("surfaces an error response before the stream starts", async () => {
    const body = { error: { code: "not_found", message: "no company 'NOPE'", request_id: "req-1" } };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(body, 404)));

    const error = await captureError(collect(apiPostStream("/companies/NOPE/chat")));
    expect([error.code, error.status, error.message]).toEqual(["not_found", 404, "no company 'NOPE'"]);
  });

  it("rejects a line that is not JSON", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(streamed('{"n":1}\n<html>\n')));

    const error = await captureError(collect(apiPostStream("/companies/FFC/chat")));
    expect(error.code).toBe("invalid_response");
  });
});
