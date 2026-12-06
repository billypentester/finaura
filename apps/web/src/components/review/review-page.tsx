"use client";

import type { CandidateStatus } from "@finura/shared-types";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { Loading } from "@/components/loading";
import { PageHeader } from "@/components/page-header";
import { QueryError } from "@/components/query-error";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Tabs, TabsList, TabsTab } from "@/components/ui/tabs";
import { formatDateTime, humanize } from "@/lib/format";
import {
  CANDIDATE_PAGE_SIZE,
  useCandidates,
  useCompanies,
  useDocument,
  useJob,
  usePendingWarningCodes,
} from "@/lib/queries";

import { BatchReview } from "./batch-review";
import { CandidateItem } from "./candidate-item";

const STATUSES: CandidateStatus[] = ["pending_review", "blocked", "approved", "rejected", "superseded"];

export function ReviewPage() {
  const { jobId } = useParams<{ jobId: string }>();
  const [status, setStatus] = useState<CandidateStatus>("pending_review");
  const [offset, setOffset] = useState(0);
  const job = useJob(jobId);
  const candidates = useCandidates(jobId, status, offset);
  const document = useDocument(job.data?.document_id ?? "");
  const companies = useCompanies();
  const warningCodes = usePendingWarningCodes(jobId);

  if (job.isPending) return <Loading />;
  if (job.isError) return <QueryError error={job.error} title="The extraction could not be loaded" />;

  const companySymbol = companies.data?.items.find((c) => c.id === document.data?.company_id)?.symbol;
  const items = candidates.data?.items ?? [];
  const total = candidates.data?.total ?? 0;

  function selectStatus(value: unknown) {
    const next = STATUSES.find((s) => s === value);
    if (!next) return;
    setStatus(next);
    setOffset(0);
  }

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        eyebrow={
          document.data ? (
            <Link href={`/documents/${document.data.id}`} className="hover:text-foreground">
              ← {companySymbol ? `${companySymbol} · ` : ""}Document
            </Link>
          ) : (
            "Review"
          )
        }
        title="Review candidate facts"
        description={
          <>
            {document.data ? <span className="text-foreground">{document.data.title}</span> : null}
            <span className="block">
              Extracted {formatDateTime(job.data.created_at)} with {job.data.extractor_version}. Approving a candidate
              makes it a verified fact; check each against its source page.
            </span>
          </>
        }
      />
      {companySymbol && status === "pending_review" ? (
        <Card>
          <CardHeader>
            <CardTitle>Batch review</CardTitle>
            <CardDescription>
              Decide many candidates from this document at once after checking them against the source pages.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <BatchReview
              jobId={jobId}
              documentId={job.data.document_id}
              companySymbol={companySymbol}
              warningCodes={warningCodes.data ?? []}
            />
          </CardContent>
        </Card>
      ) : null}

      <Tabs value={status} onValueChange={selectStatus}>
        <TabsList variant="line" aria-label="Candidate status">
          {STATUSES.map((s) => (
            <TabsTab key={s} value={s} className="gap-1.5">
              {humanize(s)}
              <span className="rounded-full bg-muted px-1.5 text-xs tabular-nums">{job.data.candidates[s]}</span>
            </TabsTab>
          ))}
        </TabsList>
      </Tabs>

      {candidates.isPending ? <Loading /> : null}
      {candidates.isError ? <QueryError error={candidates.error} /> : null}
      {candidates.data && !items.length ? (
        <p className="rounded-lg border border-dashed px-4 py-8 text-center text-sm text-muted-foreground">
          No {humanize(status).toLowerCase()} candidates.
        </p>
      ) : null}
      {items.length ? (
        <ul className="divide-y overflow-hidden rounded-lg border bg-card" aria-busy={candidates.isFetching}>
          {items.map((candidate) => (
            <li key={candidate.id}>
              <CandidateItem candidate={candidate} />
            </li>
          ))}
        </ul>
      ) : null}
      {total > CANDIDATE_PAGE_SIZE ? (
        <nav aria-label="Pages" className="flex items-center gap-3 text-sm">
          <Button variant="outline" size="sm" disabled={offset === 0} onClick={() => setOffset(offset - CANDIDATE_PAGE_SIZE)}>
            Previous
          </Button>
          <span className="text-muted-foreground">
            {offset + 1}–{Math.min(offset + CANDIDATE_PAGE_SIZE, total)} of {total}
          </span>
          <Button
            variant="outline"
            size="sm"
            disabled={offset + CANDIDATE_PAGE_SIZE >= total}
            onClick={() => setOffset(offset + CANDIDATE_PAGE_SIZE)}
          >
            Next
          </Button>
        </nav>
      ) : null}
    </div>
  );
}
