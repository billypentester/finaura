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
  useHasRole,
  useJob,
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
  const canReview = useHasRole("review");

  if (job.isPending) return <Loading />;
  if (job.isError) return <QueryError error={job.error} title="The extraction could not be loaded" />;

  const companySymbol = companies.data?.items.find((c) => c.id === document.data?.company_id)?.symbol;
  const items = candidates.data?.items ?? [];
  const warningCodes = [
    ...new Set(
      items
        .filter((c) => c.status === "pending_review")
        .flatMap((c) => c.issues.filter((i) => i.severity === "warning").map((i) => i.code)),
    ),
  ].sort();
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
        title="Review candidate facts"
        description={
          <>
            {document.data ? (
              <Link href={`/documents/${document.data.id}`} className="underline underline-offset-2">
                {document.data.title}
              </Link>
            ) : null}{" "}
            · extracted {formatDateTime(job.data.created_at)} ({job.data.extractor_version})
          </>
        }
      />
      {!canReview ? (
        <p className="text-sm text-muted-foreground">
          You can read candidates. Approving or rejecting them needs a token with the review role.
        </p>
      ) : null}

      {canReview && companySymbol && status === "pending_review" ? (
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
              warningCodes={warningCodes}
            />
          </CardContent>
        </Card>
      ) : null}

      <Tabs value={status} onValueChange={selectStatus}>
        <TabsList>
          {STATUSES.map((s) => (
            <TabsTab key={s} value={s}>
              {humanize(s)} ({job.data.candidates[s]})
            </TabsTab>
          ))}
        </TabsList>
      </Tabs>

      {candidates.isPending ? <Loading /> : null}
      {candidates.isError ? <QueryError error={candidates.error} /> : null}
      {candidates.data && !items.length ? (
        <p className="text-sm text-muted-foreground">No {humanize(status).toLowerCase()} candidates.</p>
      ) : null}
      {items.length ? (
        <ul className="divide-y rounded-lg border" aria-busy={candidates.isFetching}>
          {items.map((candidate) => (
            <li key={candidate.id}>
              <CandidateItem candidate={candidate} canReview={canReview} />
            </li>
          ))}
        </ul>
      ) : null}
      {total > CANDIDATE_PAGE_SIZE ? (
        <div className="flex items-center gap-3 text-sm">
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
        </div>
      ) : null}
    </div>
  );
}
