// Server-only: imports next/headers, so it cannot be bundled into client code.
import { cookies, headers } from "next/headers";

/** Holds the user's Finura API token. httpOnly: page scripts can never read it. */
const SESSION_COOKIE = "finura_session";
const SESSION_MAX_AGE_SECONDS = 8 * 60 * 60;

/** Where the web server reaches the Finura API (never exposed to the browser). */
export const backendUrl = (process.env.FINURA_API_URL ?? "http://localhost:8000").replace(/\/+$/, "");

export async function sessionToken(): Promise<string | undefined> {
  return (await cookies()).get(SESSION_COOKIE)?.value;
}

export async function startSession(token: string): Promise<void> {
  const secure = (await headers()).get("x-forwarded-proto") === "https";
  (await cookies()).set(SESSION_COOKIE, token, {
    httpOnly: true,
    // Strict: the cookie is never sent on cross-site requests, which blocks CSRF.
    sameSite: "strict",
    secure,
    path: "/",
    maxAge: SESSION_MAX_AGE_SECONDS,
  });
}

export async function endSession(): Promise<void> {
  (await cookies()).delete(SESSION_COOKIE);
}
