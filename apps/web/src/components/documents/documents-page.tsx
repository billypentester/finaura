"use client";

import type { DocumentType, SourceDocument } from "@finura/shared-types";
import { Plus, Search, X } from "lucide-react";
import { useState } from "react";

import { Loading } from "@/components/loading";
import { PageHeader } from "@/components/page-header";
import { QueryError } from "@/components/query-error";
import { Stat, StatGrid } from "@/components/stat";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { REVIEW_KINDS, type ReviewKind, reviewState } from "@/lib/documents";
import { humanize } from "@/lib/format";
import { useAllDocuments, useCompanies } from "@/lib/queries";

import { DocumentTable } from "./document-table";
import { UploadForm } from "./upload-form";

type Origin = SourceDocument["origin"];
type Sort = "registered" | "period";

const PAGE_SIZE = 25;

interface Filters {
  search: string;
  type: DocumentType | "";
  review: ReviewKind | "";
  origin: Origin | "";
  sort: Sort;
}

const NO_FILTERS: Filters = { search: "", type: "", review: "", origin: "", sort: "registered" };

function distinct<T extends string>(values: T[]): T[] {
  return [...new Set(values)].sort();
}

function applyFilters(documents: SourceDocument[], filters: Filters): SourceDocument[] {
  const needle = filters.search.trim().toLowerCase();
  const matching = documents.filter(
    (d) =>
      (!needle ||
        d.title.toLowerCase().includes(needle) ||
        (d.original_filename ?? "").toLowerCase().includes(needle)) &&
      (!filters.type || d.document_type === filters.type) &&
      (!filters.review || reviewState(d.latest_extraction).kind === filters.review) &&
      (!filters.origin || d.origin === filters.origin),
  );
  // The API lists newest registered first; the other order is by reporting period.
  return filters.sort === "period"
    ? [...matching].sort((a, b) => (b.reporting_period_end ?? "").localeCompare(a.reporting_period_end ?? ""))
    : matching;
}

function Summary({ documents, onReview }: { documents: SourceDocument[]; onReview: (kind: ReviewKind) => void }) {
  const pages = documents.reduce((sum, d) => sum + (d.page_count ?? 0), 0);
  const companies = new Set(documents.flatMap((d) => (d.company_id ? [d.company_id] : []))).size;
  const states = documents.map((d) => reviewState(d.latest_extraction));
  const awaiting = states.flatMap((s) => (s.kind === "awaiting_review" ? [s.pending] : []));
  const reviewed = states.filter((s) => s.kind === "reviewed").length;
  const unread = states.filter((s) => s.kind === "not_extracted" || s.kind === "failed").length;
  const link = "text-left underline-offset-2 hover:underline focus-visible:underline focus-visible:outline-none";
  return (
    <StatGrid>
      <Stat
        label="Documents"
        value={documents.length.toLocaleString("en-US")}
        detail={`${companies} ${companies === 1 ? "company" : "companies"} · ${pages.toLocaleString("en-US")} pages`}
      />
      <Stat
        label="Awaiting review"
        value={
          <button type="button" className={link} onClick={() => onReview("awaiting_review")} disabled={!awaiting.length}>
            {awaiting.length} {awaiting.length === 1 ? "document" : "documents"}
          </button>
        }
        detail={`${awaiting.reduce((sum, n) => sum + n, 0).toLocaleString("en-US")} candidate facts pending`}
      />
      <Stat
        label="Reviewed"
        value={
          <button type="button" className={link} onClick={() => onReview("reviewed")} disabled={!reviewed}>
            {reviewed} {reviewed === 1 ? "document" : "documents"}
          </button>
        }
        detail="Nothing left pending in the latest extraction"
      />
      <Stat
        label="Not read yet"
        value={unread}
        detail={unread ? "Not extracted, or the extraction failed" : "Every document has been extracted"}
      />
    </StatGrid>
  );
}

function FilterBar({
  filters,
  onChange,
  documents,
}: {
  filters: Filters;
  onChange: (filters: Filters) => void;
  documents: SourceDocument[];
}) {
  const set = <K extends keyof Filters>(key: K, value: Filters[K]) => onChange({ ...filters, [key]: value });
  const active = filters.search || filters.type || filters.review || filters.origin;
  const present = new Set(documents.map((d) => reviewState(d.latest_extraction).kind));
  const reviews = REVIEW_KINDS.filter((r) => present.has(r.kind));
  const types = distinct(documents.map((d) => d.document_type));
  const origins = distinct(documents.map((d) => d.origin));
  return (
    <div className="flex flex-wrap items-center gap-2">
      <label className="relative min-w-56 flex-1 sm:max-w-80">
        <span className="sr-only">Search documents</span>
        <Search aria-hidden className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground" />
        <Input
          type="search"
          value={filters.search}
          onChange={(e) => set("search", e.target.value)}
          placeholder="Search titles and file names"
          className="pl-8"
        />
      </label>
      <NativeSelect aria-label="Document type" value={filters.type} onChange={(e) => set("type", types.find((t) => t === e.target.value) ?? "")}>
        <option value="">All types</option>
        {types.map((t) => (
          <option key={t} value={t}>
            {humanize(t)}
          </option>
        ))}
      </NativeSelect>
      <NativeSelect
        aria-label="Review"
        value={filters.review}
        onChange={(e) => set("review", reviews.find((r) => r.kind === e.target.value)?.kind ?? "")}
      >
        <option value="">Any review state</option>
        {reviews.map((r) => (
          <option key={r.kind} value={r.kind}>
            {r.label}
          </option>
        ))}
      </NativeSelect>
      <NativeSelect aria-label="Ingestion" value={filters.origin} onChange={(e) => set("origin", origins.find((o) => o === e.target.value) ?? "")}>
        <option value="">Any ingestion</option>
        {origins.map((o) => (
          <option key={o} value={o}>
            {humanize(o)}
          </option>
        ))}
      </NativeSelect>
      <NativeSelect aria-label="Sort" value={filters.sort} onChange={(e) => set("sort", e.target.value === "period" ? "period" : "registered")}>
        <option value="registered">Newest registered</option>
        <option value="period">Latest period end</option>
      </NativeSelect>
      {active ? (
        <Button variant="ghost" size="sm" onClick={() => onChange({ ...NO_FILTERS, sort: filters.sort })}>
          <X data-icon="inline-start" />
          Clear
        </Button>
      ) : null}
    </div>
  );
}

function Pager({ page, pages, total, onPage }: { page: number; pages: number; total: number; onPage: (page: number) => void }) {
  if (pages <= 1) return null;
  const first = page * PAGE_SIZE + 1;
  return (
    <nav aria-label="Pages" className="flex items-center justify-between gap-3 text-sm">
      <span className="text-muted-foreground tabular-nums">
        {first}–{Math.min(first + PAGE_SIZE - 1, total)} of {total}
      </span>
      <div className="flex gap-2">
        <Button variant="outline" size="sm" disabled={page === 0} onClick={() => onPage(page - 1)}>
          Previous
        </Button>
        <Button variant="outline" size="sm" disabled={page >= pages - 1} onClick={() => onPage(page + 1)}>
          Next
        </Button>
      </div>
    </nav>
  );
}

export function DocumentsPage() {
  const [company, setCompany] = useState<string | undefined>(undefined);
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [page, setPage] = useState(0);
  const [registering, setRegistering] = useState(false);
  const companies = useCompanies();
  const documents = useAllDocuments(company);

  const all = documents.data ?? [];
  const matching = applyFilters(all, filters);
  const pages = Math.ceil(matching.length / PAGE_SIZE);
  const current = Math.min(page, Math.max(pages - 1, 0));

  function filter(next: Filters) {
    setFilters(next);
    setPage(0);
  }

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        eyebrow="Workspace"
        title="Documents & review"
        description="Original reports, their extraction jobs, and the candidate facts waiting for review. Nothing becomes a verified fact until it is approved."
        actions={
          <>
            <label className="flex items-center gap-2 text-sm">
              <span className="text-muted-foreground">Company</span>
              <NativeSelect
                value={company ?? ""}
                onChange={(e) => {
                  setCompany(e.target.value || undefined);
                  setPage(0);
                }}
              >
                <option value="">All</option>
                {companies.data?.items.map((c) => (
                  <option key={c.id} value={c.symbol}>
                    {c.symbol}
                  </option>
                ))}
              </NativeSelect>
            </label>
            <Button onClick={() => setRegistering(!registering)} aria-expanded={registering} aria-controls="register-report">
              <Plus data-icon="inline-start" />
              Register a report
            </Button>
          </>
        }
      />

      {registering ? (
        <Card id="register-report">
          <CardHeader>
            <CardTitle>Register a report</CardTitle>
            <CardDescription>
              Upload the original PDF. Extraction produces candidate facts; nothing becomes a verified fact until a
              reviewer approves it.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <UploadForm defaultCompany={company} />
          </CardContent>
        </Card>
      ) : null}

      {documents.isPending ? <Loading label="Loading documents…" /> : null}
      {documents.isError ? <QueryError error={documents.error} /> : null}
      {documents.data ? (
        <>
          <Summary documents={all} onReview={(review) => filter({ ...filters, review })} />
          <section aria-label="Documents" className="flex flex-col gap-3">
            <FilterBar filters={filters} onChange={filter} documents={all} />
            <DocumentTable
              documents={matching.slice(current * PAGE_SIZE, (current + 1) * PAGE_SIZE)}
              companies={company ? undefined : companies.data?.items}
              empty={all.length ? "No document matches these filters." : "No documents are registered yet."}
            />
            <Pager page={current} pages={pages} total={matching.length} onPage={setPage} />
          </section>
        </>
      ) : null}
    </div>
  );
}
