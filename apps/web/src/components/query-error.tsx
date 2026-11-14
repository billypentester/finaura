"use client";

import { CircleAlert } from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { ApiError } from "@/lib/api-client";

/** Explains a failed API call. */
export function QueryError({ error, title = "Could not load this" }: { error: Error; title?: string }) {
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
  return error instanceof Error ? error.message : "Something went wrong.";
}
