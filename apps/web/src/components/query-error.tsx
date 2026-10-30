"use client";

import { CircleAlert, LogIn } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { buttonVariants } from "@/components/ui/button";
import { ApiError } from "@/lib/api-client";

/** Explains a failed API call. A missing or expired session links to sign-in. */
export function QueryError({ error, title = "Could not load this" }: { error: Error; title?: string }) {
  const pathname = usePathname();
  if (error instanceof ApiError && error.status === 401) {
    return (
      <Alert>
        <LogIn />
        <AlertTitle>Sign in to see this</AlertTitle>
        <AlertDescription className="flex flex-col items-start gap-2">
          <p>This data needs a Finura API token.</p>
          <Link
            href={`/sign-in?next=${encodeURIComponent(pathname)}`}
            className={buttonVariants({ size: "sm" })}
          >
            Sign in
          </Link>
        </AlertDescription>
      </Alert>
    );
  }
  const requestId = error instanceof ApiError ? error.requestId : null;
  return (
    <Alert variant="destructive">
      <CircleAlert />
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription>
        <p>{error.message}</p>
        {requestId ? <p className="font-mono text-xs opacity-70">Request {requestId}</p> : null}
      </AlertDescription>
    </Alert>
  );
}

/** The message to show for a failed mutation. */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError && error.status === 401) return "Your session has ended. Sign in again.";
  return error instanceof Error ? error.message : "Something went wrong.";
}
