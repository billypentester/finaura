import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { GET, POST } from "./route";

function call(handler: typeof GET, path: string[], init: ConstructorParameters<typeof NextRequest>[1] = {}) {
  const request = new NextRequest(`http://localhost:3000/api/backend/${path.join("/")}?limit=5`, init);
  return handler(request, { params: Promise.resolve({ path }) });
}

describe("API proxy", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("forwards to /api/v1 with only safe headers", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response('{"ok":true}', { status: 200, headers: { "content-type": "application/json", "set-cookie": "x=1" } }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const response = await call(GET, ["companies", "FFC", "prices"], { headers: { cookie: "x=1", authorization: "Bearer forged", accept: "application/json" } });

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("http://localhost:8000/api/v1/companies/FFC/prices?limit=5");
    const sent = new Headers(init.headers);
    expect(sent.get("accept")).toBe("application/json");
    expect(sent.get("authorization")).toBeNull();
    expect(sent.get("cookie")).toBeNull(); // the browser's cookies never reach the API
    expect(response.status).toBe(200);
    expect(response.headers.get("set-cookie")).toBeNull();
    expect(response.headers.get("cache-control")).toBe("no-store");
  });

  it("passes the API's error status through", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status: 404 })));
    const response = await call(GET, ["companies", "XYZ"]);
    expect(response.status).toBe(404);
  });

  it.each([[[".."]], [["companies", "a b"]], [["%2e%2e"]]])("refuses unsafe paths %j", async (path) => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const response = await call(GET, path);
    expect(response.status).toBe(400);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("refuses cross-site writes", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const response = await call(POST, ["candidate-facts", "c1", "approve"], {
      method: "POST",
      headers: { "sec-fetch-site": "cross-site" },
      body: "{}",
    });
    expect(response.status).toBe(403);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("reports an unreachable API without internal details", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("connect ECONNREFUSED 10.0.0.5:8000")));
    const response = await call(GET, ["companies"]);
    expect(response.status).toBe(502);
    const body = await response.json();
    expect(body.error.code).toBe("backend_unreachable");
    expect(JSON.stringify(body)).not.toContain("10.0.0.5");
  });
});
