import type { Company, SourceDocument } from "@finura/shared-types";
import Link from "next/link";

import { JobBadge, OriginBadge, ReviewBadge } from "@/components/evidence/status-badge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatDate, humanize } from "@/lib/format";

/**
 * Registered documents. With `companies`, a column names each document's
 * company (for lists that span companies).
 */
export function DocumentTable({
  documents,
  companies,
  empty = "No documents are registered yet.",
}: {
  documents: SourceDocument[];
  companies?: Company[];
  empty?: string;
}) {
  if (!documents.length) {
    return <p className="rounded-lg border border-dashed px-4 py-8 text-center text-sm text-muted-foreground">{empty}</p>;
  }
  const symbols = new Map(companies?.map((c) => [c.id, c.symbol]));
  return (
    <Table framed>
        <TableHeader>
          <TableRow>
            <TableHead>Document</TableHead>
            {companies ? <TableHead>Company</TableHead> : null}
            <TableHead>Period end</TableHead>
            <TableHead>Ingestion</TableHead>
            <TableHead>Extraction</TableHead>
            <TableHead>Review</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {documents.map((d) => (
            <TableRow key={d.id}>
              <TableCell className="max-w-[30rem] min-w-64 whitespace-normal">
                <Link href={`/documents/${d.id}`} className="font-medium underline-offset-2 hover:underline">
                  {d.title}
                </Link>
                <span className="block truncate text-xs text-muted-foreground">
                  {[humanize(d.document_type), d.original_filename, d.page_count === null ? null : `${d.page_count} pages`]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
              </TableCell>
              {companies ? (
                <TableCell className="text-xs font-semibold tracking-wide">
                  {d.company_id ? (symbols.get(d.company_id) ?? "—") : "—"}
                </TableCell>
              ) : null}
              <TableCell className="whitespace-nowrap tabular-nums">
                {d.reporting_period_end ? formatDate(d.reporting_period_end) : "—"}
              </TableCell>
              <TableCell>
                <OriginBadge origin={d.origin} />
              </TableCell>
              <TableCell>
                {d.latest_extraction ? (
                  <JobBadge status={d.latest_extraction.status} />
                ) : (
                  <span className="text-xs text-muted-foreground">—</span>
                )}
              </TableCell>
              <TableCell>
                {d.latest_extraction && d.latest_extraction.candidate_count > 0 ? (
                  <Link href={`/review/${d.latest_extraction.job_id}`} className="rounded-4xl hover:opacity-80">
                    <ReviewBadge extraction={d.latest_extraction} />
                  </Link>
                ) : (
                  <ReviewBadge extraction={d.latest_extraction} />
                )}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
  );
}
