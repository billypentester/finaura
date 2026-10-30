import type { SourceDocument } from "@finura/shared-types";
import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatDate, humanize } from "@/lib/format";

export function DocumentTable({ documents }: { documents: SourceDocument[] }) {
  if (!documents.length) {
    return <p className="text-sm text-muted-foreground">No documents are registered yet.</p>;
  }
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Title</TableHead>
          <TableHead>Type</TableHead>
          <TableHead>Period end</TableHead>
          <TableHead className="text-right">Pages</TableHead>
          <TableHead>Status</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {documents.map((d) => (
          <TableRow key={d.id}>
            <TableCell className="max-w-96">
              <Link href={`/documents/${d.id}`} className="font-medium underline-offset-2 hover:underline">
                {d.title}
              </Link>
              {d.original_filename ? (
                <span className="block truncate text-xs text-muted-foreground">{d.original_filename}</span>
              ) : null}
            </TableCell>
            <TableCell>{humanize(d.document_type)}</TableCell>
            <TableCell>{d.reporting_period_end ? formatDate(d.reporting_period_end) : "—"}</TableCell>
            <TableCell className="text-right tabular-nums">{d.page_count ?? "—"}</TableCell>
            <TableCell>
              <Badge variant={d.evidence_status === "verified" ? "secondary" : "outline"}>
                {humanize(d.evidence_status)}
              </Badge>
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
