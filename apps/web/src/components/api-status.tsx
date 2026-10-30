"use client";

import type { ReadinessResponse } from "@finura/shared-types";
import { useQuery } from "@tanstack/react-query";

import { Badge } from "@/components/ui/badge";
import { ApiError, apiGet } from "@/lib/api-client";

export const readinessQueryKey = ["health", "ready"] as const;
const READINESS_POLL_MS = 30_000;

function describeError(error: Error): string {
  if (error instanceof ApiError && error.status === 503) {
    return "The API is running but cannot reach its database.";
  }
  return error.message;
}

export function ApiStatus() {
  const { data, error, isPending } = useQuery({
    queryKey: readinessQueryKey,
    queryFn: ({ signal }) => apiGet<ReadinessResponse>("/health/ready", { signal }),
    retry: false,
    refetchInterval: READINESS_POLL_MS,
  });

  const connected = data?.status === "ok";

  return (
    <section aria-label="Backend status" className="flex flex-col gap-1.5 text-sm" aria-live="polite">
      <div className="flex items-center justify-between gap-2">
        <span className="text-muted-foreground">Backend</span>
        {isPending ? (
          <Badge variant="outline">Checking…</Badge>
        ) : connected ? (
          <Badge>Connected</Badge>
        ) : (
          <Badge variant="destructive">Unavailable</Badge>
        )}
      </div>
      {!isPending && !connected ? (
        <p className="text-xs text-muted-foreground">
          {error ? describeError(error) : "The API reported a degraded state."}
        </p>
      ) : null}
    </section>
  );
}
