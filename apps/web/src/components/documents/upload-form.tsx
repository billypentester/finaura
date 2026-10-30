"use client";

import type { DocumentType, SourceDocument } from "@finura/shared-types";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Upload } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import type { FormEvent } from "react";

import { errorMessage } from "@/components/query-error";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { ApiError, apiPost } from "@/lib/api-client";
import { humanize } from "@/lib/format";
import { useCompanies } from "@/lib/queries";

const DOCUMENT_TYPES: DocumentType[] = [
  "quarterly_report",
  "half_year_report",
  "annual_report",
  "financial_results_announcement",
  "corporate_announcement",
  "other",
];
const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/;

function existingDocumentId(error: unknown): string | null {
  if (!(error instanceof ApiError) || error.code !== "duplicate_document") return null;
  return UUID.exec(error.message)?.[0] ?? null;
}

/** Register an original PDF with its provenance (ingest role). */
export function UploadForm({ defaultCompany }: { defaultCompany?: string }) {
  const companies = useCompanies();
  const router = useRouter();
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: (form: FormData) => apiPost<SourceDocument>("/documents", { body: form, timeoutMs: 120_000 }),
    onSuccess: async (document) => {
      await queryClient.invalidateQueries({ queryKey: ["documents"] });
      router.push(`/documents/${document.id}`);
    },
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    // Optional fields are sent only when filled in, so unknown values stay empty.
    for (const name of ["publication_date", "reporting_period_end", "source_url"]) {
      if (!form.get(name)) form.delete(name);
    }
    mutation.mutate(form);
  }

  const duplicate = existingDocumentId(mutation.error);

  return (
    <form onSubmit={submit} className="grid gap-3 sm:grid-cols-2">
      <div className="flex flex-col gap-1.5 sm:col-span-2">
        <Label htmlFor="file">PDF file (original, unmodified)</Label>
        <Input id="file" name="file" type="file" accept="application/pdf,.pdf" required />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="company_symbol">Company</Label>
        <NativeSelect id="company_symbol" name="company_symbol" required defaultValue={defaultCompany} className="w-full">
          {companies.data?.items.map((c) => (
            <option key={c.id} value={c.symbol}>
              {c.symbol} · {c.name}
            </option>
          ))}
        </NativeSelect>
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="document_type">Document type</Label>
        <NativeSelect id="document_type" name="document_type" required className="w-full">
          {DOCUMENT_TYPES.map((t) => (
            <option key={t} value={t}>
              {humanize(t)}
            </option>
          ))}
        </NativeSelect>
      </div>
      <div className="flex flex-col gap-1.5 sm:col-span-2">
        <Label htmlFor="title">Title</Label>
        <Input id="title" name="title" required maxLength={512} placeholder="FFC condensed interim report, 30 Sep 2026" />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="reporting_period_end">Reporting period end</Label>
        <Input id="reporting_period_end" name="reporting_period_end" type="date" />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="publication_date">Publication date</Label>
        <Input id="publication_date" name="publication_date" type="date" />
      </div>
      <div className="flex flex-col gap-1.5 sm:col-span-2">
        <Label htmlFor="source_url">Source URL (optional)</Label>
        <Input id="source_url" name="source_url" type="url" maxLength={2048} />
      </div>
      <div className="flex flex-col items-start gap-2 sm:col-span-2">
        <Button type="submit" disabled={mutation.isPending}>
          <Upload data-icon="inline-start" />
          {mutation.isPending ? "Uploading…" : "Register document"}
        </Button>
        {mutation.isError ? (
          <p role="alert" className="text-sm text-destructive">
            {errorMessage(mutation.error)}{" "}
            {duplicate ? (
              <Link href={`/documents/${duplicate}`} className="underline underline-offset-2">
                Open it
              </Link>
            ) : null}
          </p>
        ) : null}
      </div>
    </form>
  );
}
