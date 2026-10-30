"use server";

import { redirect } from "next/navigation";

import { backendUrl, endSession, startSession } from "@/lib/session";

export interface SignInState {
  error: string | null;
}

/** Only same-site relative paths, so the form cannot redirect elsewhere. */
function safeNext(value: FormDataEntryValue | null): string {
  return typeof value === "string" && value.startsWith("/") && !value.startsWith("//")
    ? value
    : "/";
}

export async function signIn(_previous: SignInState, form: FormData): Promise<SignInState> {
  const token = String(form.get("token") ?? "").trim();
  if (!token) return { error: "Enter your API token." };

  let response: Response;
  try {
    // Check the token before storing it, so a typo is reported here.
    response = await fetch(`${backendUrl}/api/v1/me`, {
      headers: { Accept: "application/json", Authorization: `Bearer ${token}` },
      cache: "no-store",
      signal: AbortSignal.timeout(10_000),
    });
  } catch {
    return { error: "The web server could not reach the Finura API. Check that it is running." };
  }
  if (response.status === 401) return { error: "That token was not accepted by the Finura API." };
  if (!response.ok) return { error: `The Finura API answered HTTP ${response.status}.` };

  await startSession(token);
  redirect(safeNext(form.get("next")));
}

export async function signOut(): Promise<void> {
  await endSession();
  redirect("/sign-in");
}
