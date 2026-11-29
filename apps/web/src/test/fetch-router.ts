import { vi } from "vitest";

type Handler = (url: URL, init: RequestInit | undefined) => unknown;

/**
 * Stub `fetch` with JSON responses chosen by "METHOD /path" (path relative to
 * the API proxy). A handler may return `[status, body]` for errors, or a
 * `Response` (e.g. a stream) as it is.
 */
export function routeFetch(routes: Record<string, Handler>) {
  const calls: { method: string; url: URL; init: RequestInit | undefined }[] = [];
  const fetchMock = vi.fn(async (input: string, init?: RequestInit) => {
    const url = new URL(input, "http://localhost");
    const method = init?.method ?? "GET";
    calls.push({ method, url, init });
    const key = `${method} ${url.pathname.replace(/^\/api\/backend/, "")}`;
    const handler = routes[key];
    if (!handler) return new Response(JSON.stringify({ error: { code: "not_found", message: key, request_id: null } }), { status: 404 });
    const result = handler(url, init);
    if (result instanceof Response) return result;
    const [status, body] = Array.isArray(result) && typeof result[0] === "number" ? result : [200, result];
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetchMock);
  return calls;
}
