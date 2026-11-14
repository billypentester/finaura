"use client";

import type { PsxFetchedReport, PsxReportFetch, PsxReportList } from "@finura/shared-types";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Search } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { errorMessage } from "@/components/query-error";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { apiGet, apiPost } from "@/lib/api-client";
import { formatDate, humanize } from "@/lib/format";

function reportsPath(symbol: string): string {
  return `/companies/${encodeURIComponent(symbol)}/reports`;
}

function FetchOutcomes({ items }: { items: PsxFetchedReport[] }) {
  if (!items.length) {
    return <p className="text-sm text-muted-foreground">Every announced report is already stored.</p>;
  }
  return (
    <ul className="flex flex-col gap-1 text-sm">
      {items.map((item) => (
        <li key={item.announcement.pdf_url} className="flex flex-wrap items-baseline gap-x-2">
          <Badge variant={item.outcome === "failed" ? "destructive" : "secondary"}>{humanize(item.outcome)}</Badge>
          {item.document_id ? (
            <Link href={`/documents/${item.document_id}`} className="underline underline-offset-2">
              {item.announcement.title}
            </Link>
          ) : (
            <span>{item.announcement.title}</span>
          )}
          {item.outcome === "registered" ? (
            <span className="text-muted-foreground">extracting; open the document for its progress</span>
          ) : null}
          {item.message ? <span className="text-muted-foreground">{item.message}</span> : null}
        </li>
      ))}
    </ul>
  );
}

/** Results reports the company announced on PSX: which are stored, and fetching the rest. */
export function PsxReports({ symbol }: { symbol: string }) {
  const [requested, setRequested] = useState(false);
  const queryClient = useQueryClient();
  // The announcements come from a remote database: read only when asked.
  const reports = useQuery({
    queryKey: ["company", symbol, "psx-reports"],
    queryFn: ({ signal }) => apiGet<PsxReportList>(reportsPath(symbol), { signal, timeoutMs: 60_000 }),
    enabled: requested,
  });
  const fetchNew = useMutation({
    mutationFn: () => apiPost<PsxReportFetch>(`${reportsPath(symbol)}/fetch`, { timeoutMs: 300_000 }),
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: ["company", symbol, "psx-reports"] }),
        queryClient.invalidateQueries({ queryKey: ["documents"] }),
      ]),
  });
  const items = reports.data?.items ?? [];
  const missing = items.filter((item) => item.document_id === null).length;

  return (
    <section aria-label="Results reports on PSX" className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-medium">Results reports on PSX</h3>
        <Button
          variant="outline"
          size="sm"
          onClick={() => (requested ? reports.refetch() : setRequested(true))}
          disabled={reports.isFetching}
        >
          <Search data-icon="inline-start" />
          {reports.isFetching ? "Looking…" : "Find new reports"}
        </Button>
      </div>
      {reports.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {errorMessage(reports.error)}
        </p>
      ) : null}
      {reports.data ? (
        <>
          <ul className="flex flex-col gap-1 text-sm">
            {items.map((item) => (
              <li key={item.announcement.pdf_url} className="flex flex-wrap items-baseline gap-x-2">
                <span className="text-muted-foreground tabular-nums">{formatDate(item.announcement.posted_on)}</span>
                <a
                  href={item.announcement.pdf_url}
                  target="_blank"
                  rel="noreferrer"
                  className="underline underline-offset-2"
                >
                  {item.announcement.title}
                </a>
                {item.document_id ? (
                  <Link href={`/documents/${item.document_id}`}>
                    <Badge variant="secondary">stored</Badge>
                  </Link>
                ) : (
                  <Badge variant="outline">new</Badge>
                )}
              </li>
            ))}
          </ul>
          <p className="text-xs text-muted-foreground">
            Listed from the {reports.data.source}; the PDFs are the companies&apos; filings on PSX.
          </p>
          {missing ? (
            <div className="flex flex-col items-start gap-1">
              <Button size="sm" onClick={() => fetchNew.mutate()} disabled={fetchNew.isPending}>
                <Download data-icon="inline-start" />
                {fetchNew.isPending
                  ? "Downloading…"
                  : `Download and extract ${missing} new report${missing === 1 ? "" : "s"}`}
              </Button>
              <p className="text-xs text-muted-foreground">
                Scanned reports are read only when OCR is enabled for the API.
              </p>
            </div>
          ) : null}
        </>
      ) : null}
      {fetchNew.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {errorMessage(fetchNew.error)}
        </p>
      ) : null}
      {fetchNew.data ? <FetchOutcomes items={fetchNew.data.items} /> : null}
    </section>
  );
}
