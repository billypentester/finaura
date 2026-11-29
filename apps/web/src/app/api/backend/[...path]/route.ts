import type { NextRequest } from "next/server";

/** Where the web server reaches the Finura API (never exposed to the browser). */
const backendUrl = (process.env.FINURA_API_URL ?? "http://localhost:8000").replace(/\/+$/, "");

// Long enough for a price refresh (the API retries the price source) and PDF uploads.
const UPSTREAM_TIMEOUT_MS = 120_000;
// The AI analyst streams an answer that can take minutes on a CPU; this limits
// the whole stream. Between chunks, Node's fetch waits at most 300 seconds, and
// the API gives up sooner (FINURA_LLM_TIMEOUT_SECONDS, at most 280).
const CHAT_TIMEOUT_MS = 30 * 60_000;
const CHAT_PATH = /^\/api\/v1\/companies\/[^/]+\/chat$/;
const SEGMENT = /^[A-Za-z0-9._-]+$/;
const REQUEST_HEADERS = ["accept", "content-type"] as const;
const RESPONSE_HEADERS = ["content-type", "x-request-id", "retry-after"] as const;

function errorResponse(status: number, code: string, message: string): Response {
  return Response.json({ error: { code, message, request_id: null } }, { status });
}

function upstreamPath(segments: string[]): string | null {
  const valid = segments.every((s) => SEGMENT.test(s) && s !== "." && s !== "..");
  return valid ? `/api/v1/${segments.join("/")}` : null;
}

/**
 * Forward a browser request to the Finura API under /api/v1, passing on only
 * the headers it needs (never the browser's cookies).
 */
async function forward(request: NextRequest, ctx: RouteContext<"/api/backend/[...path]">) {
  const path = upstreamPath((await ctx.params).path);
  if (path === null) return errorResponse(400, "invalid_path", "invalid API path");

  // Writes only from this site, so another website cannot make a visitor's browser post here.
  const site = request.headers.get("sec-fetch-site");
  if (request.method !== "GET" && site !== null && site !== "same-origin") {
    return errorResponse(403, "cross_site_request", "cross-site requests are not allowed");
  }

  const headers = new Headers();
  for (const name of REQUEST_HEADERS) {
    const value = request.headers.get(name);
    if (value !== null) headers.set(name, value);
  }

  // `duplex` is required by Node's fetch to stream a request body (document
  // uploads); the DOM RequestInit type does not declare it.
  const init: RequestInit & { duplex: "half" } = {
    method: request.method,
    headers,
    body: request.method === "GET" ? undefined : request.body,
    duplex: "half",
    cache: "no-store",
    redirect: "manual",
    signal: AbortSignal.any([
      request.signal,
      AbortSignal.timeout(CHAT_PATH.test(path) ? CHAT_TIMEOUT_MS : UPSTREAM_TIMEOUT_MS),
    ]),
  };

  let upstream: Response;
  try {
    upstream = await fetch(`${backendUrl}${path}${request.nextUrl.search}`, init);
  } catch (cause) {
    const timedOut = cause instanceof DOMException && cause.name === "TimeoutError";
    return timedOut
      ? errorResponse(504, "upstream_timeout", "The Finura API did not respond in time.")
      : errorResponse(
          502,
          "backend_unreachable",
          "The web server could not reach the Finura API. Check that it is running " +
            "(FINURA_API_URL).",
        );
  }

  const responseHeaders = new Headers({ "cache-control": "no-store" });
  for (const name of RESPONSE_HEADERS) {
    const value = upstream.headers.get(name);
    if (value !== null) responseHeaders.set(name, value);
  }
  return new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
}

export const GET = forward;
export const POST = forward;
