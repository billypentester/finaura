"use client";

import { useState } from "react";

import { Loading } from "@/components/loading";
import { PageHeader } from "@/components/page-header";
import { QueryError } from "@/components/query-error";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { NativeSelect } from "@/components/ui/native-select";
import { useCompanies, useDocuments, useHasRole } from "@/lib/queries";

import { DocumentTable } from "./document-table";
import { UploadForm } from "./upload-form";

export function DocumentsPage() {
  const [company, setCompany] = useState<string | undefined>(undefined);
  const companies = useCompanies();
  const documents = useDocuments(company);
  const canIngest = useHasRole("ingest");

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Documents and review"
        description="Original reports, their extraction jobs, and the candidate facts waiting for review."
        actions={
          <label className="flex items-center gap-2 text-sm">
            <span className="text-muted-foreground">Company</span>
            <NativeSelect value={company ?? ""} onChange={(e) => setCompany(e.target.value || undefined)}>
              <option value="">All</option>
              {companies.data?.items.map((c) => (
                <option key={c.id} value={c.symbol}>
                  {c.symbol}
                </option>
              ))}
            </NativeSelect>
          </label>
        }
      />
      {documents.isPending ? <Loading /> : null}
      {documents.isError ? <QueryError error={documents.error} /> : null}
      {documents.data ? (
        <>
          <DocumentTable documents={documents.data.items} />
          {documents.data.total > documents.data.items.length ? (
            <p className="text-xs text-muted-foreground">
              Showing the newest {documents.data.items.length} of {documents.data.total}.
            </p>
          ) : null}
        </>
      ) : null}
      {canIngest ? (
        <Card>
          <CardHeader>
            <CardTitle>Register a report</CardTitle>
            <CardDescription>
              Upload the original PDF. Extraction produces candidate facts; nothing becomes a verified
              fact until a reviewer approves it.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <UploadForm defaultCompany={company} />
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}
