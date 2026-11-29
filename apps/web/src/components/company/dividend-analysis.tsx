"use client";

import type { DividendAnalysis as Analysis, DividendAttribution, DividendYear, StatementScope } from "@finura/shared-types";

import { Loading } from "@/components/loading";
import { QueryError } from "@/components/query-error";
import { Badge } from "@/components/ui/badge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatDate, formatDecimal, formatMetric, humanize } from "@/lib/format";
import { useDividendAnalysis } from "@/lib/queries";

const ATTRIBUTION: Record<DividendAttribution, { label: string; explanation: string } | null> = {
  matched: null,
  unmatched: {
    label: "not matched",
    explanation: "No single run of dividends adds up to the source's total for the year, so nothing is calculated.",
  },
  unconfirmed: {
    label: "unconfirmed",
    explanation:
      "After the last year the source covers: the dividends since, not checked against a total (they may include the next year's interims).",
  },
};

const ZERO = /^0+(\.0+)?$/;

function perShare(value: string | null, currency: string): string {
  return value === null ? "—" : `${currency} ${formatDecimal(value, 4, 2)}`;
}

function ratio(value: string | null, unit: "ratio" | "times"): string {
  return value === null ? "—" : formatMetric(value, unit, null);
}

function Summary({ analysis }: { analysis: Analysis }) {
  const { summary } = analysis;
  const sentences: string[] = [];
  if (summary.dividend_yield !== null && summary.latest_fiscal_year && analysis.price && analysis.price_date) {
    sentences.push(
      `${summary.latest_fiscal_year}'s dividends are ${formatMetric(summary.dividend_yield, "ratio", null)} of the final price of ${analysis.currency} ${formatDecimal(analysis.price, 2, 2)} on ${formatDate(analysis.price_date)}.`,
    );
  } else if (summary.dividend_yield_reason) {
    sentences.push(`No yield: ${summary.dividend_yield_reason}.`);
  }
  sentences.push(
    `Paid in ${summary.years_paid} of ${summary.years_matched} matched years (the source covers ${summary.years_covered}); ${summary.consecutive_years} in a row to the latest; ${summary.cuts} ${summary.cuts === 1 ? "cut" : "cuts"}.`,
  );
  if (summary.growth_rate !== null) {
    sentences.push(
      `Dividend per share grew ${formatMetric(summary.growth_rate, "ratio", null)} a year from ${summary.growth_from} to ${summary.growth_to}.`,
    );
  } else if (summary.growth_reason) {
    sentences.push(`No growth rate: ${summary.growth_reason}.`);
  }
  return <p className="text-sm">{sentences.join(" ")}</p>;
}

function YearRow({ year, currency }: { year: DividendYear; currency: string }) {
  const flag = ATTRIBUTION[year.attribution];
  // The EPS input is typed loosely (a JSON object), as calculation inputs are.
  const reported = year.eps?.value;
  const sources = year.eps?.third_party_sources;
  const epsThirdParty = Array.isArray(sources) && sources.length > 0;
  return (
    <TableRow>
      <TableCell>
        <span className="flex flex-wrap items-center gap-1">
          {year.fiscal_year}
          {flag ? (
            <Badge variant="outline" title={flag.explanation}>
              {flag.label}
            </Badge>
          ) : null}
        </span>
      </TableCell>
      <TableCell title={year.dividends.map((d) => `${formatDate(d.ex_date)}: ${d.dividend_per_share}`).join("\n")}>
        {year.dividends.length}
      </TableCell>
      <TableCell className="text-right tabular-nums">{perShare(year.dividend_per_share, currency)}</TableCell>
      <TableCell className="text-right tabular-nums">
        {year.bonus_percent && !ZERO.test(year.bonus_percent) ? `${formatDecimal(year.bonus_percent, 2)}%` : "—"}
      </TableCell>
      <TableCell className="text-right tabular-nums">{perShare(year.dividend_per_share_adjusted, currency)}</TableCell>
      <TableCell
        className="text-right tabular-nums"
        title={typeof reported === "string" ? `as reported: ${reported}` : undefined}
      >
        {perShare(year.eps_adjusted, currency)}
        {year.eps_adjusted !== null && epsThirdParty ? <sup aria-label="third-party EPS">†</sup> : null}
      </TableCell>
      <TableCell className="text-right tabular-nums">{ratio(year.payout_ratio, "ratio")}</TableCell>
      <TableCell className="text-right tabular-nums">{ratio(year.dividend_cover, "times")}</TableCell>
    </TableRow>
  );
}

/**
 * Dividends per fiscal year (matched to the year they were declared for),
 * restated for bonus issues, with payout, cover, yield and consistency.
 * Everything here is third-party, so provisional.
 */
export function DividendAnalysis({ symbol, scope }: { symbol: string; scope: StatementScope }) {
  const query = useDividendAnalysis(symbol, scope);
  const analysis = query.data;
  const notes = analysis?.years.filter((y) => y.notes.length) ?? [];
  return (
    <section aria-label="Dividend analysis" className="flex flex-col gap-3">
      <h3 className="text-base font-medium">By fiscal year</h3>
      {query.isPending ? <Loading label="Loading the dividend analysis…" /> : null}
      {query.isError ? <QueryError error={query.error} /> : null}
      {analysis ? (
        <>
          <Summary analysis={analysis} />
          {analysis.years.length ? (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Year</TableHead>
                    <TableHead>Dividends</TableHead>
                    <TableHead className="text-right">Per share, declared</TableHead>
                    <TableHead className="text-right">Bonus issue</TableHead>
                    <TableHead className="text-right">Per share, today&apos;s shares</TableHead>
                    <TableHead className="text-right">EPS, today&apos;s shares</TableHead>
                    <TableHead className="text-right">Payout</TableHead>
                    <TableHead className="text-right">Cover</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {analysis.years.map((year) => (
                    <YearRow key={year.fiscal_year} year={year} currency={analysis.currency} />
                  ))}
                </TableBody>
              </Table>
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">
              The source ({analysis.distribution_source}) lists no fiscal-year dividends for {symbol} yet.
            </p>
          )}
          {notes.length ? (
            <ul className="flex flex-col gap-1 text-xs text-muted-foreground">
              {notes.flatMap((y) =>
                y.notes.map((note) => (
                  <li key={`${y.fiscal_year}-${note}`}>
                    <span className="font-medium">{y.fiscal_year}:</span> {note}
                  </li>
                )),
              )}
            </ul>
          ) : null}
          <p className="text-xs text-muted-foreground">
            Provisional, third-party: dated dividends from {analysis.dividend_source} are matched to the fiscal year
            they were declared for using {analysis.distribution_source}&apos;s yearly totals, which also list bonus
            issues. Per-share figures are restated to today&apos;s share count. EPS is from {humanize(scope)}{" "}
            statements († third-party). {analysis.analysis_version}.
          </p>
        </>
      ) : null}
    </section>
  );
}
