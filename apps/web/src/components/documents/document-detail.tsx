"use client";

import type { IngestionJob, JobStatus, SourceDocument } from "@finura/shared-types";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FileSearch, Play, RotateCcw } from "lucide-react";
import Link from "next/link";
import { useParams, usePathname, useRouter, useSearchParams } from "next/navigation";
import type { ReactNode } from "react";

import { Loading } from "@/components/loading";
import { PageHeader } from "@/components/page-header";
import { QueryError, errorMessage } from "@/components/query-error";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { NativeSelect } from "@/components/ui/native-select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { apiPost } from "@/lib/api-client";
import { formatBytes, formatDate, formatDateTime, formatDecimal, humanize } from "@/lib/format";
import { queryKeys, useCompanies, useDocument, useDocumentPage, useHasRole, useJobs } from "@/lib/queries";

const JOB_BADGE: Record<JobStatus, "default" | "secondary" | "outline" | "destructive"> = {
  queued: "outline",
  running: "outline",
  succeeded: "secondary",
  succeeded_with_warnings: "secondary",
  failed: "destructive",
};

function DocumentFacts({ document }: { document: SourceDocument }) {
  const companies = useCompanies();
  const company = companies.data?.items.find((c) => c.id === document.company_id);
  const companyLink = company ? (
    <Link href={`/companies/${company.symbol}`} className="underline underline-offset-2">
      {company.symbol}
    </Link>
  ) : (
    "—"
  );
  const rows: [string, ReactNode][] = [
    ["Company", companyLink],
    ["Type", humanize(document.document_type)],
    ["Reporting period end", document.reporting_period_end ? formatDate(document.reporting_period_end) : "—"],
    ["Published", document.publication_date ? formatDate(document.publication_date) : "—"],
    ["Pages", document.page_count ?? "—"],
    ["File", `${document.original_filename ?? "—"} · ${formatBytes(document.byte_size)}`],
    ["SHA-256", <span key="sha" className="font-mono text-xs break-all">{document.content_sha256}</span>],
    ["Origin", `${humanize(document.origin)}${document.registered_by ? ` by ${document.registered_by}` : ""}, ${formatDateTime(document.retrieved_at)}`],
    ["Source", document.source_url ?? "—"],
    ["Usage restrictions", document.usage_restrictions ?? "—"],
  ];
  return (
    <dl className="grid grid-cols-1 gap-x-6 gap-y-2 text-sm sm:grid-cols-[auto_1fr]">
      {rows.map(([label, value]) => (
        <div key={label} className="contents">
          <dt className="text-muted-foreground">{label}</dt>
          <dd className="min-w-0 break-words">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function ExtractButton({ document, jobs }: { document: SourceDocument; jobs: IngestionJob[] }) {
  const queryClient = useQueryClient();
  const reextract = jobs.length > 0;
  const mutation = useMutation({
    mutationFn: () =>
      apiPost<IngestionJob>(`/documents/${document.id}/ingestion-jobs`, {
        params: reextract ? { reextract: true } : undefined,
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.jobs(document.id) }),
  });
  const busy = jobs.some((j) => j.status === "queued" || j.status === "running");

  function start() {
    if (
      reextract &&
      !window.confirm(
        "Extract this document again? Undecided candidates of earlier extractions will be superseded. " +
          "Approved facts are kept.",
      )
    ) {
      return;
    }
    mutation.mutate();
  }

  return (
    <div className="flex flex-col items-end gap-1">
      <Button variant={reextract ? "outline" : "default"} size="sm" onClick={start} disabled={busy || mutation.isPending}>
        {reextract ? <RotateCcw data-icon="inline-start" /> : <Play data-icon="inline-start" />}
        {reextract ? "Extract again" : "Extract facts"}
      </Button>
      {mutation.isError ? (
        <p role="alert" className="text-xs text-destructive">
          {errorMessage(mutation.error)}
        </p>
      ) : null}
    </div>
  );
}

function JobCard({ job, latest }: { job: IngestionJob; latest: boolean }) {
  const failed = job.reconciliations.filter((r) => r.status !== "passed");
  const counts = job.candidates;
  return (
    <Card size="sm">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          Extraction {formatDateTime(job.created_at)}
          <Badge variant={JOB_BADGE[job.status]}>{humanize(job.status)}</Badge>
          {latest ? null : <Badge variant="outline">earlier</Badge>}
        </CardTitle>
        <CardDescription>
          {job.extractor_version} · OCR {job.ocr_enabled ? "on" : "off"} · requested by {job.requested_by}
        </CardDescription>
        {job.candidate_count > 0 ? (
          <CardAction>
            <Link href={`/review/${job.id}`} className={buttonVariants({ size: "sm" })}>
              <FileSearch data-icon="inline-start" />
              Review candidates
            </Link>
          </CardAction>
        ) : null}
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {job.status === "queued" || job.status === "running" ? <Loading label="Extracting… this page updates by itself." /> : null}
        {job.error_message ? (
          <p role="alert" className="text-sm text-destructive">
            {job.error_code}: {job.error_message}
          </p>
        ) : null}
        {job.candidate_count > 0 ? (
          <p className="text-sm">
            {job.candidate_count} candidates: {counts.pending_review} awaiting review, {counts.blocked} blocked,{" "}
            {counts.approved} approved, {counts.rejected} rejected, {counts.superseded} superseded.
          </p>
        ) : null}
        {job.reconciliations.length ? (
          <details>
            <summary className="cursor-pointer text-sm">
              Reconciliation checks: {job.reconciliations.length - failed.length} of {job.reconciliations.length} passed
            </summary>
            <Table className="mt-2">
              <TableHeader>
                <TableRow>
                  <TableHead>Check</TableHead>
                  <TableHead>Period</TableHead>
                  <TableHead className="text-right">Difference</TableHead>
                  <TableHead>Result</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {job.reconciliations.map((r) => (
                  <TableRow key={`${r.check}-${r.scope}-${r.period_end}`}>
                    <TableCell>
                      {r.description}
                      <span className="block text-xs text-muted-foreground">{humanize(r.scope)}</span>
                    </TableCell>
                    <TableCell>{formatDate(r.period_end)}</TableCell>
                    <TableCell className="text-right tabular-nums">{formatDecimal(r.difference)}</TableCell>
                    <TableCell>
                      <Badge variant={r.status === "passed" ? "secondary" : "destructive"}>{humanize(r.status)}</Badge>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </details>
        ) : null}
        {job.warnings.length ? (
          <details>
            <summary className="cursor-pointer text-sm">{job.warnings.length} extraction warnings</summary>
            <ul className="mt-2 list-disc pl-5 text-sm text-muted-foreground">
              {job.warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          </details>
        ) : null}
      </CardContent>
    </Card>
  );
}

/** The original text of one page, as the latest successful extraction read it. */
export function PageViewer({ document, pageCount }: { document: SourceDocument; pageCount: number }) {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const requested = Number(searchParams.get("page"));
  const page = Number.isInteger(requested) && requested >= 1 && requested <= pageCount ? requested : null;
  const content = useDocumentPage(document.id, page);

  function select(value: string) {
    const params = new URLSearchParams(searchParams);
    if (value) params.set("page", value);
    else params.delete("page");
    router.replace(`${pathname}?${params.toString()}`, { scroll: false });
  }

  if (!pageCount) return null;
  return (
    <section className="flex flex-col gap-3" aria-labelledby="page-viewer">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="page-viewer" className="font-medium">
          Page text
        </h2>
        <NativeSelect aria-label="Page" value={page ?? ""} onChange={(e) => select(e.target.value)}>
          <option value="">Choose a page</option>
          {Array.from({ length: pageCount }, (_, i) => i + 1).map((n) => (
            <option key={n} value={n}>
              Page {n}
            </option>
          ))}
        </NativeSelect>
      </div>
      {page === null ? (
        <p className="text-sm text-muted-foreground">Choose a page to read the text the extractor saw.</p>
      ) : content.isPending ? (
        <Loading />
      ) : content.isError ? (
        <QueryError error={content.error} title={`Page ${page} could not be loaded`} />
      ) : (
        <div className="flex flex-col gap-2">
          <p className="text-xs text-muted-foreground">
            {humanize(content.data.text_source)}
            {content.data.ocr_confidence ? ` · OCR confidence ${formatDecimal(content.data.ocr_confidence, 2)}` : ""}
            {content.data.statement_type ? ` · ${humanize(content.data.statement_type)}` : ""}
            {content.data.statement_scope ? ` (${content.data.statement_scope})` : ""}
          </p>
          <pre className="max-h-[32rem] overflow-auto rounded-lg border bg-muted/30 p-3 font-mono text-xs leading-relaxed whitespace-pre-wrap">
            {content.data.text || "(no text)"}
          </pre>
        </div>
      )}
    </section>
  );
}

export function DocumentDetail() {
  const { id } = useParams<{ id: string }>();
  const document = useDocument(id);
  const jobs = useJobs(id);
  const canIngest = useHasRole("ingest");

  if (document.isPending) return <Loading />;
  if (document.isError) return <QueryError error={document.error} title="The document could not be loaded" />;

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title={document.data.title}
        description={<Link href="/documents" className="underline underline-offset-2">All documents</Link>}
        actions={canIngest && jobs.data ? <ExtractButton document={document.data} jobs={jobs.data} /> : null}
      />
      <DocumentFacts document={document.data} />
      <section className="flex flex-col gap-3">
        <h2 className="font-medium">Extraction</h2>
        {jobs.isPending ? <Loading /> : null}
        {jobs.isError ? <QueryError error={jobs.error} /> : null}
        {jobs.data?.length === 0 ? (
          <p className="text-sm text-muted-foreground">This document has not been extracted yet.</p>
        ) : null}
        {jobs.data?.map((job, index) => <JobCard key={job.id} job={job} latest={index === 0} />)}
      </section>
      <PageViewer
        document={document.data}
        // Registration may not know the page count; extraction always records it.
        pageCount={document.data.page_count ?? jobs.data?.find((j) => j.page_count)?.page_count ?? 0}
      />
    </div>
  );
}
