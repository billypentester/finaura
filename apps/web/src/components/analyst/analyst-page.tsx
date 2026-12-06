"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useEffect } from "react";

import { AnalystChat } from "./analyst-chat";

/**
 * The analyst page: `?company=FFC` (a company report's "Ask the analyst")
 * focuses the conversation on that company.
 */
export function AnalystPage() {
  const router = useRouter();
  const requested = useSearchParams().get("company")?.trim().toUpperCase() || null;

  // The chat keeps the focus; drop it from the address so a reload does not bring it back.
  useEffect(() => {
    if (requested) router.replace("/", { scroll: false });
  }, [requested, router]);

  return <AnalystChat initialFocus={requested} />;
}
