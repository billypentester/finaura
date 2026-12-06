import type { components, paths } from "./api";

export type { components, paths };

type Schemas = components["schemas"];

export type Company = Schemas["CompanyRead"];
export type CompanyPage = Schemas["CompanyPage"];
export type CompanyResolution = Schemas["CompanyResolution"];
export type LivenessResponse = Schemas["LivenessResponse"];
export type ReadinessResponse = Schemas["ReadinessResponse"];
export type ErrorResponse = Schemas["ErrorResponse"];

export type FinancialFact = Schemas["FinancialFactRead"];
export type FactList = Schemas["FactList"];
export type StatementScope = Schemas["StatementScope"];
export type StatementType = Schemas["StatementType"];
export type PeriodType = Schemas["PeriodType"];
export type FactUnit = Schemas["FactUnit"];

export type CalculationRun = Schemas["CalculationRunRead"];
export type CalculationStatus = Schemas["CalculationStatusRead"];
export type MetricValue = Schemas["MetricValueRead"];
export type MetricUnit = Schemas["MetricUnit"];
export type MetricStatus = Schemas["MetricStatus"];
export type MetricDefinition = Schemas["MetricDefinitionRead"];

export type Price = Schemas["PriceRead"];
export type PriceList = Schemas["PriceList"];
export type PriceRefresh = Schemas["RefreshRead"];

export type DividendList = Schemas["DividendList"];
export type Dividend = Schemas["DividendRead"];
export type DividendIssue = Dividend["issues"][number];
export type DividendRefresh = Schemas["DividendRefreshRead"];
export type DividendAnalysis = Schemas["DividendAnalysisRead"];
export type DividendYear = Schemas["DividendYearRead"];
export type DividendAttribution = DividendYear["attribution"];

export type ValuationRun = Schemas["ValuationRunRead"];
export type ValuationValue = Schemas["ValuationValueRead"];
export type ValuationStatus = Schemas["ValuationStatusRead"];
export type ValuationModelRunCreate = Schemas["ValuationModelRunCreate"];
/** The market-based default assumptions, as the API returns them (decimals as strings), with
 * the defaults version and the dividends and EPS their payout comes from. */
export type ValuationModelDefaults = Schemas["ValuationModelDefaultsRead"];
export type ValuationModelRun = Schemas["ValuationModelRunRead"];
export type ValuationModelValue = Schemas["ModelValueRead"];
export type ValuationModelStatus = Schemas["ValuationModelStatusRead"];
export type ScenarioAssumptions = Schemas["ScenarioAssumptionsInput-Input"];
export type ValuationScenario = ValuationModelValue["scenario"];
export type Sensitivity = Schemas["SensitivityRead"];
/** A free cash flow base of the discounted cash flow: the primary one, or an alternative
 * shown for comparison only, with its periods, checks and why it is (not) primary. */
export type FcfBase = Schemas["FcfBaseRead"];
export type FcfBaseMethod = Schemas["BaseMethod"];
export type FcfFlag = Schemas["FcfFlagRead"];
export type FcfBoundary = Schemas["FcfBoundaryRead"];
export type FcfBasePeriod = Schemas["FcfBasePeriodRead"];

export type SourceDocument = Schemas["DocumentRead"];
export type DocumentList = Schemas["DocumentList"];
export type DocumentType = Schemas["DocumentType"];
export type DocumentPage = Schemas["PageRead"];
export type IngestionJob = Schemas["JobRead"];
export type JobStatus = Schemas["JobStatus"];
export type ExtractionSummary = Schemas["ExtractionSummary"];
export type Reconciliation = Schemas["ReconciliationRead"];

export type Candidate = Schemas["CandidateRead"];
export type CandidateList = Schemas["CandidateList"];
export type CandidateStatus = Schemas["CandidateStatus"];
export type CandidateIssue = Schemas["IssueRead"];
export type AutoApproval = Schemas["AutoApprovalRead"];
export type ApproveRequest = Schemas["ApproveRequest"];
export type RejectRequest = Schemas["RejectRequest"];

export type ReviewBatch = Schemas["BatchRead"];
export type ReviewBatchCreate = Schemas["BatchCreate"];
export type ReviewBatchFilters = Schemas["BatchFilters"];
export type ReviewBatchApply = Schemas["BatchApply"];
export type BatchDecision = Schemas["BatchDecision"];

export type ExternalCheck = Schemas["ExternalCheckRead"];
export type CheckStatus = Schemas["CheckStatus"];
export type Observation = Schemas["ObservationRead"];
export type ObservationList = Schemas["ObservationList"];
export type ObservationRefresh = Schemas["ObservationRefreshRead"];

export type PsxReportList = Schemas["ReportList"];
export type PsxReport = Schemas["ReportRead"];
export type PsxReportFetch = Schemas["FetchResult"];
export type PsxFetchedReport = Schemas["FetchedReportRead"];

export type Statement = Schemas["StatementRead"];
export type StatementKind = Schemas["StatementKind"];
export type StatementSection = Schemas["StatementSectionRead"];
export type StatementLine = Schemas["StatementLineRead"];
export type StatementCell = Schemas["StatementCellRead"];
export type ThirdPartyValue = Schemas["ThirdPartyValueRead"];
export type Emphasis = Schemas["Emphasis"];
export type Frequency = Schemas["Frequency"];
export type Column = Schemas["ColumnRead"];
export type MetricTable = Schemas["MetricTableRead"];
export type MetricRow = Schemas["MetricRowRead"];

export type CompanyBrief = Schemas["CompanyBriefRead"];
export type BriefStatement = Schemas["BriefStatement"];
export type BriefValue = Schemas["BriefValue"];
export type BriefCaveat = Schemas["BriefCaveat"];

export type ChatQuestion = Schemas["ChatQuestion"];
export type ChatAnswer = Schemas["ChatAnswerRead"];
export type FigureCheck = Schemas["FigureCheckRead"];
export type ChatEvent = Schemas["ChatEvent"];
