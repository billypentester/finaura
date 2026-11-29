import type { ErrorResponse } from "@finura/shared-types";

const DEFAULT_TIMEOUT_MS = 10_000;
export const NETWORK_ERROR_MESSAGE =
  "The Finura web server could not be reached. Check that the web app is still running.";

/**
 * The browser never calls the Finura API directly: requests go to this
 * same-origin route, which forwards to it from the server
 * (see app/api/backend/[...path]/route.ts). Paths are relative to /api/v1.
 */
export const API_PROXY_PATH = "/api/backend";

/** An error returned by the Finura API, or a failure to reach it. */
export class ApiError extends Error {
  constructor(
    message: string,
    readonly code: string,
    readonly status: number | null,
    readonly requestId: string | null = null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function isErrorResponse(body: unknown): body is ErrorResponse {
  if (typeof body !== "object" || body === null || !("error" in body)) return false;
  const { error } = body;
  return (
    typeof error === "object" &&
    error !== null &&
    "code" in error &&
    typeof error.code === "string" &&
    "message" in error &&
    typeof error.message === "string"
  );
}

async function readJson(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    // A non-JSON body (e.g. a proxy error page) is reported as an unexpected response.
    return undefined;
  }
}

export interface ApiRequestOptions {
  signal?: AbortSignal;
  timeoutMs?: number;
  /** Query parameters; undefined values are left out. */
  params?: Record<string, string | number | boolean | undefined>;
}

export interface ApiSendOptions extends ApiRequestOptions {
  /** A JSON body, or a multipart form (for document uploads). */
  body?: unknown;
}

function buildUrl(path: string, params: ApiRequestOptions["params"]): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params ?? {})) {
    if (value !== undefined) query.set(key, String(value));
  }
  const search = query.size ? `?${query.toString()}` : "";
  return `${API_PROXY_PATH}${path}${search}`;
}

/** Send a request and return the response once it is known to have succeeded. */
async function send(method: "GET" | "POST", path: string, options: ApiSendOptions): Promise<Response> {
  const timeout = AbortSignal.timeout(options.timeoutMs ?? DEFAULT_TIMEOUT_MS);
  const signal = options.signal ? AbortSignal.any([options.signal, timeout]) : timeout;
  const headers: Record<string, string> = { Accept: "application/json" };
  let body: BodyInit | undefined;
  if (options.body instanceof FormData) {
    body = options.body; // fetch sets the multipart boundary
  } else if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.body);
  }

  let response: Response;
  try {
    response = await fetch(buildUrl(path, options.params), { method, headers, body, signal });
  } catch (cause) {
    throw networkError(cause);
  }

  if (!response.ok) {
    const parsed = await readJson(response);
    if (isErrorResponse(parsed)) {
      throw new ApiError(
        parsed.error.message,
        parsed.error.code,
        response.status,
        parsed.error.request_id,
      );
    }
    throw new ApiError(
      `Unexpected response from the Finura API (HTTP ${response.status}).`,
      "unexpected_response",
      response.status,
    );
  }
  return response;
}

function networkError(cause: unknown): ApiError {
  const timedOut = cause instanceof DOMException && cause.name === "TimeoutError";
  return new ApiError(
    timedOut ? "The Finura API did not respond in time." : NETWORK_ERROR_MESSAGE,
    timedOut ? "timeout" : "network_error",
    null,
  );
}

async function request<T>(method: "GET" | "POST", path: string, options: ApiSendOptions): Promise<T> {
  const response = await send(method, path, options);
  const parsed = await readJson(response);
  if (parsed === undefined) {
    throw new ApiError("The Finura API returned an invalid response.", "invalid_response", response.status);
  }
  // Trusted to match T: both sides share the types generated from the backend OpenAPI schema.
  return parsed as T;
}

/** GET a JSON resource. `path` is relative to /api/v1, e.g. "/companies/FFC". */
export function apiGet<T>(path: string, options: ApiRequestOptions = {}): Promise<T> {
  return request<T>("GET", path, options);
}

/** POST to the API. `path` is relative to /api/v1. */
export function apiPost<T>(path: string, options: ApiSendOptions = {}): Promise<T> {
  return request<T>("POST", path, options);
}

function parseLine<T>(line: string, status: number): T {
  try {
    // Trusted to match T, as in `request`.
    return JSON.parse(line) as T;
  } catch {
    throw new ApiError("The Finura API returned an invalid response.", "invalid_response", status);
  }
}

/**
 * POST to an API endpoint that streams NDJSON, yielding each line's object as
 * it arrives. `timeoutMs` limits the whole stream.
 */
export async function* apiPostStream<T>(path: string, options: ApiSendOptions = {}): AsyncGenerator<T> {
  const response = await send("POST", path, options);
  if (!response.body) {
    throw new ApiError("The Finura API returned an invalid response.", "invalid_response", response.status);
  }
  // Aborting `signal` (or the timeout) cancels the response, ending the loop below.
  const lines = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let pending = "";
  try {
    for (;;) {
      const { done, value } = await lines.read();
      pending += value ?? "";
      const complete = done ? [pending] : pending.split("\n");
      pending = done ? "" : (complete.pop() ?? "");
      for (const line of complete) {
        if (line.trim()) yield parseLine<T>(line, response.status);
      }
      if (done) return;
    }
  } catch (cause) {
    throw cause instanceof ApiError ? cause : networkError(cause);
  } finally {
    lines.releaseLock();
  }
}
