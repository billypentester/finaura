"use client";

import type {
  CalculationStatus,
  CandidateList,
  CandidateStatus,
  Company,
  CompanyPage,
  CompanyResolution,
  DividendAnalysis,
  DividendList,
  DocumentList,
  DocumentPage,
  Frequency,
  IngestionJob,
  MetricDefinition,
  MetricTable,
  ObservationList,
  PriceList,
  SourceDocument,
  Statement,
  StatementKind,
  StatementScope,
  ValuationModelStatus,
  ValuationStatus,
} from "@finura/shared-types";
import { useQuery } from "@tanstack/react-query";

import { apiGet } from "@/lib/api-client";

/** Query keys, grouped so a mutation can invalidate everything about one company. */
export const queryKeys = {
  companies: ["companies"] as const,
  company: (symbol: string) => ["company", symbol] as const,
  resolve: (query: string) => ["resolve", query] as const,
  prices: (symbol: string, limit: number) => ["company", symbol, "prices", limit] as const,
  dividends: (symbol: string) => ["company", symbol, "dividends"] as const,
  // Under the dividends key, so refreshing dividends refreshes the analysis too.
  dividendAnalysis: (symbol: string, scope: StatementScope) =>
    ["company", symbol, "dividends", "analysis", scope] as const,
  valuation: (symbol: string, scope: StatementScope) => ["company", symbol, "valuation", scope] as const,
  valuationModels: (symbol: string, scope: StatementScope) =>
    ["company", symbol, "valuation-models", scope] as const,
  statement: (symbol: string, statement: StatementKind, scope: StatementScope, frequency: Frequency) =>
    ["company", symbol, "statement", statement, scope, frequency] as const,
  metricTable: (symbol: string, scope: StatementScope, frequency: Frequency) =>
    ["company", symbol, "metric-table", scope, frequency] as const,
  calculations: (symbol: string, scope: StatementScope) =>
    ["company", symbol, "calculations", scope] as const,
  metricDefinitions: ["metric-definitions"] as const,
  observations: (symbol: string) => ["company", symbol, "observations"] as const,
  documents: (company: string | undefined) => ["documents", company ?? "all"] as const,
  document: (id: string) => ["document", id] as const,
  jobs: (documentId: string) => ["document", documentId, "jobs"] as const,
  page: (documentId: string, page: number) => ["document", documentId, "page", page] as const,
  job: (id: string) => ["job", id] as const,
  candidates: (jobId: string, status: CandidateStatus | undefined, offset: number) =>
    ["job", jobId, "candidates", status ?? "all", offset] as const,
};

export function useCompanies() {
  return useQuery({
    queryKey: queryKeys.companies,
    queryFn: ({ signal }) => apiGet<CompanyPage>("/companies", { signal, params: { limit: 100 } }),
  });
}

export function useCompany(symbol: string) {
  return useQuery({
    queryKey: queryKeys.company(symbol),
    queryFn: ({ signal }) => apiGet<Company>(`/companies/${encodeURIComponent(symbol)}`, { signal }),
  });
}

export function resolveCompany(query: string, signal?: AbortSignal): Promise<CompanyResolution> {
  return apiGet<CompanyResolution>("/companies/resolve", { signal, params: { query } });
}

export function usePrices(symbol: string, limit: number) {
  return useQuery({
    queryKey: queryKeys.prices(symbol, limit),
    queryFn: ({ signal }) =>
      apiGet<PriceList>(`/companies/${encodeURIComponent(symbol)}/prices`, {
        signal,
        params: { limit },
      }),
  });
}

/** Third-party dividend history, newest first, with the issues found in each event. */
export function useDividends(symbol: string) {
  return useQuery({
    queryKey: queryKeys.dividends(symbol),
    queryFn: ({ signal }) =>
      apiGet<DividendList>(`/companies/${encodeURIComponent(symbol)}/dividends`, { signal }),
  });
}

/** Dividends per fiscal year with payout, cover and yield; `scope` chooses the EPS. */
export function useDividendAnalysis(symbol: string, scope: StatementScope) {
  return useQuery({
    queryKey: queryKeys.dividendAnalysis(symbol, scope),
    queryFn: ({ signal }) =>
      apiGet<DividendAnalysis>(`/companies/${encodeURIComponent(symbol)}/dividends/analysis`, {
        signal,
        params: { scope },
      }),
  });
}

/** The latest discounted cash flow and dividend discount run in a scope, with its assumptions. */
export function useValuationModels(symbol: string, scope: StatementScope) {
  return useQuery({
    queryKey: queryKeys.valuationModels(symbol, scope),
    queryFn: ({ signal }) =>
      apiGet<ValuationModelStatus>(`/companies/${encodeURIComponent(symbol)}/valuation-model-runs/latest`, {
        signal,
        params: { scope },
      }),
  });
}

/** The latest stored valuation run in a scope, and whether its inputs are still current. */
export function useValuation(symbol: string, scope: StatementScope) {
  return useQuery({
    queryKey: queryKeys.valuation(symbol, scope),
    queryFn: ({ signal }) =>
      apiGet<ValuationStatus>(`/companies/${encodeURIComponent(symbol)}/valuation-runs/latest`, {
        signal,
        params: { scope },
      }),
  });
}

/** A statement in the standard template: verified facts, third-party figures where none. */
export function useStatement(
  symbol: string,
  statement: StatementKind,
  scope: StatementScope,
  frequency: Frequency,
) {
  return useQuery({
    queryKey: queryKeys.statement(symbol, statement, scope, frequency),
    queryFn: ({ signal }) =>
      apiGet<Statement>(`/companies/${encodeURIComponent(symbol)}/statements/${statement}`, {
        signal,
        params: { scope, frequency },
      }),
  });
}

/** Every defined metric by fiscal period, from the latest calculation run. */
export function useMetricTable(symbol: string, scope: StatementScope, frequency: Frequency) {
  return useQuery({
    queryKey: queryKeys.metricTable(symbol, scope, frequency),
    queryFn: ({ signal }) =>
      apiGet<MetricTable>(`/companies/${encodeURIComponent(symbol)}/metric-table`, {
        signal,
        params: { scope, frequency },
      }),
  });
}

export function useCalculationStatus(symbol: string, scope: StatementScope) {
  return useQuery({
    queryKey: queryKeys.calculations(symbol, scope),
    queryFn: ({ signal }) =>
      apiGet<CalculationStatus>(
        `/companies/${encodeURIComponent(symbol)}/calculation-runs/latest`,
        { signal, params: { scope } },
      ),
  });
}

/** Third-party figures stored for a company (most recent periods first). */
export function useObservations(symbol: string) {
  return useQuery({
    queryKey: queryKeys.observations(symbol),
    queryFn: ({ signal }) =>
      apiGet<ObservationList>(`/companies/${encodeURIComponent(symbol)}/observations`, {
        signal,
        params: { limit: 2000 },
      }),
  });
}

export function useMetricDefinitions() {
  return useQuery({
    queryKey: queryKeys.metricDefinitions,
    queryFn: ({ signal }) => apiGet<MetricDefinition[]>("/metric-definitions", { signal }),
    staleTime: Infinity,
  });
}

export function useDocuments(company: string | undefined) {
  return useQuery({
    queryKey: queryKeys.documents(company),
    queryFn: ({ signal }) =>
      apiGet<DocumentList>("/documents", { signal, params: { company, limit: 100 } }),
  });
}

const MAX_DOCUMENT_PAGE = 100; // the API's limit

/** Every registered document (newest first), fetched a page at a time; for summaries and filtering. */
export function useAllDocuments(company: string | undefined) {
  return useQuery({
    queryKey: [...queryKeys.documents(company), "all-pages"],
    queryFn: async ({ signal }) => {
      const items: SourceDocument[] = [];
      for (let offset = 0; ; offset += MAX_DOCUMENT_PAGE) {
        const page = await apiGet<DocumentList>("/documents", {
          signal,
          params: { company, limit: MAX_DOCUMENT_PAGE, offset },
        });
        items.push(...page.items);
        if (!page.items.length || offset + page.items.length >= page.total) break;
      }
      return items;
    },
  });
}

export function useDocument(id: string) {
  return useQuery({
    queryKey: queryKeys.document(id),
    queryFn: ({ signal }) => apiGet<SourceDocument>(`/documents/${id}`, { signal }),
    enabled: id !== "",
  });
}

const ACTIVE_JOB_POLL_MS = 2_000;

function isActive(job: IngestionJob): boolean {
  return job.status === "queued" || job.status === "running";
}

export function useJobs(documentId: string) {
  return useQuery({
    queryKey: queryKeys.jobs(documentId),
    queryFn: ({ signal }) => apiGet<IngestionJob[]>(`/documents/${documentId}/ingestion-jobs`, { signal }),
    // Poll while an extraction is in progress.
    refetchInterval: (query) =>
      query.state.data?.some(isActive) ? ACTIVE_JOB_POLL_MS : false,
  });
}

export function useJob(id: string) {
  return useQuery({
    queryKey: queryKeys.job(id),
    queryFn: ({ signal }) => apiGet<IngestionJob>(`/ingestion-jobs/${id}`, { signal }),
    refetchInterval: (query) =>
      query.state.data && isActive(query.state.data) ? ACTIVE_JOB_POLL_MS : false,
  });
}

export function useDocumentPage(documentId: string, page: number | null) {
  return useQuery({
    queryKey: queryKeys.page(documentId, page ?? 0),
    queryFn: ({ signal }) => apiGet<DocumentPage>(`/documents/${documentId}/pages/${page}`, { signal }),
    enabled: page !== null,
    staleTime: Infinity,
  });
}

export const CANDIDATE_PAGE_SIZE = 100;
const MAX_CANDIDATE_PAGE = 500; // the API's limit

/** Warning codes on any pending candidate of a job: what a batch may acknowledge. */
export function usePendingWarningCodes(jobId: string) {
  return useQuery({
    queryKey: ["job", jobId, "pending-warning-codes"],
    queryFn: async ({ signal }) => {
      const codes = new Set<string>();
      for (let offset = 0; ; offset += MAX_CANDIDATE_PAGE) {
        const page = await apiGet<CandidateList>(`/ingestion-jobs/${jobId}/candidates`, {
          signal,
          params: { status: "pending_review", limit: MAX_CANDIDATE_PAGE, offset },
        });
        for (const candidate of page.items) {
          for (const issue of candidate.issues) {
            if (issue.severity === "warning") codes.add(issue.code);
          }
        }
        if (!page.items.length || offset + page.items.length >= page.total) break;
      }
      return [...codes].sort();
    },
  });
}

export function useCandidates(jobId: string, status: CandidateStatus | undefined, offset: number) {
  return useQuery({
    queryKey: queryKeys.candidates(jobId, status, offset),
    queryFn: ({ signal }) =>
      apiGet<CandidateList>(`/ingestion-jobs/${jobId}/candidates`, {
        signal,
        params: { status, limit: CANDIDATE_PAGE_SIZE, offset },
      }),
    placeholderData: (previous) => previous,
  });
}
