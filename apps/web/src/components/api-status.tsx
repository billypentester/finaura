"use client";

import type { ReadinessResponse } from "@finura/shared-types";
import { useQuery } from "@tanstack/react-query";
import { cn } from "cn";

import { ApiError, apiGet } from "@/lib/api-client";

export const readinessQueryKey = ["health", "ready"] as const;
const READINESS_POLL_MS = 30_000;

function describeError(error: Error): string {
  if (error instanceof ApiError && error.status === 503) {
    return "The API is running but cannot reach its database.";
  }
  return error.message;
}

type State = "checking" | "connected" | "unavailable";

const STATES: Record<State, { label: string; dot: string; text: string }> = {
  checking: { label: "Checking…", dot: "bg-muted-foreground/50 animate-pulse", text: "text-muted-foreground" },
  connected: { label: "Connected", dot: "bg-positive", text: "text-positive" },
  unavailable: { label: "Unavailable", dot: "bg-destructive", text: "text-destructive" },
};

/** The backend's readiness, polled. `compact` shows only a dot (the collapsed sidebar). */
export function ApiStatus({ compact = false }: { compact?: boolean }) {
  const { data, error, isPending } = useQuery({
    queryKey: readinessQueryKey,
    queryFn: ({ signal }) => apiGet<ReadinessResponse>("/health/ready", { signal }),
    retry: false,
    refetchInterval: READINESS_POLL_MS,
  });

  const state: State = isPending ? "checking" : data?.status === "ok" ? "connected" : "unavailable";
  const { label, dot, text } = STATES[state];
  const detail =
    state === "unavailable" ? (error ? describeError(error) : "The API reported a degraded state.") : null;

  return (
    <section
      aria-label="Backend status"
      aria-live="polite"
      className={cn("flex flex-col gap-1 text-xs", compact && "items-center")}
      title={compact ? `Backend ${label.toLowerCase()}${detail ? `: ${detail}` : ""}` : undefined}
    >
      <div className="flex items-center gap-2">
        <span aria-hidden className={cn("size-2 shrink-0 rounded-full", dot)} />
        <span className={compact ? "sr-only" : "text-muted-foreground"}>Backend</span>
        <span className={cn("font-medium", text, compact && "sr-only")}>{label}</span>
      </div>
      {detail ? <p className={cn("leading-snug text-muted-foreground", compact && "sr-only")}>{detail}</p> : null}
    </section>
  );
}
