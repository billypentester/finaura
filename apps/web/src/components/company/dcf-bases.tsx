"use client";

import type { FcfBase, FcfBaseMethod, FcfBasePeriod, FcfFlag, ValuationModelRun } from "@finura/shared-types";
import { useState } from "react";

import { FigureText } from "@/components/evidence/figure";
import { Badge } from "@/components/ui/badge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatMetric, formatMoney } from "@/lib/format";

import { Breakdown, PerShare, SCENARIO_NAMES, SCENARIOS, SensitivityTable } from "./valuation-model-parts";

/** How a period counts in its base: added, taken off, or its share of an average. */
function counts(weight: string): string {
  const share = Number(weight);
  if (share === 1) return "added";
  if (share === -1) return "taken off";
  return `1/${Math.round(1 / share)} of the average`;
}

function source(period: FcfBasePeriod): string {
  return period.third_party_sources.length ? `third-party (${period.third_party_sources.join(", ")})` : "verified";
}

function Periods({ base, currency }: { base: FcfBase; currency: string }) {
  if (!base.periods.length) return null;
  const revenue = base.periods.some((p) => p.revenue !== null);
  return (
    <Table framed aria-label={`${base.name} periods`}>
      <TableHeader>
        <TableRow>
          <TableHead>Period</TableHead>
          <TableHead>Counts as</TableHead>
          <TableHead className="text-right">Operating cash flow</TableHead>
          <TableHead className="text-right">Capital expenditure</TableHead>
          <TableHead className="text-right">Free cash flow</TableHead>
          {revenue ? <TableHead className="text-right">Revenue</TableHead> : null}
          <TableHead>Source</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {base.periods.map((p) => (
          <TableRow key={`${p.label}-${p.weight}`}>
            <TableCell>{p.label}</TableCell>
            <TableCell className="text-muted-foreground">{counts(p.weight)}</TableCell>
            {[p.operating_cash_flow, p.capital_expenditure, p.free_cash_flow].map((amount, i) => (
              <TableCell key={i} className="text-right tabular-nums">
                {formatMoney(amount, currency)}
              </TableCell>
            ))}
            {revenue ? (
              <TableCell className="text-right tabular-nums">
                {p.revenue === null ? "—" : formatMoney(p.revenue, currency)}
              </TableCell>
            ) : null}
            <TableCell className="text-muted-foreground">{source(p)}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function Comparability({ base }: { base: FcfBase }) {
  if (!base.boundaries.length) return null;
  const change = (value: string | null) => (value === null ? "not available" : formatMetric(value, "ratio", null));
  return (
    <Table framed aria-label={`${base.name} comparability`}>
      <TableHeader>
        <TableRow>
          <TableHead>Years</TableHead>
          <TableHead className="text-right">Revenue change</TableHead>
          <TableHead className="text-right">Total assets change</TableHead>
          <TableHead>Comparable?</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {base.boundaries.map((b) => (
          <TableRow key={b.later}>
            <TableCell>
              {b.earlier} to {b.later}
            </TableCell>
            <TableCell className="text-right tabular-nums">{change(b.revenue_change)}</TableCell>
            <TableCell className="text-right tabular-nums">{change(b.total_assets_change)}</TableCell>
            <TableCell title={b.reason}>
              {b.outcome === "comparable" ? "yes" : b.outcome === "unknown" ? "cannot be tested" : "possible structural break"}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function Checks({ flags, version }: { flags: FcfFlag[]; version: string }) {
  return (
    <section aria-label="Free cash flow checks" className="flex flex-col gap-1">
      <h5 className="text-sm font-medium">
        Cash flow checks <span className="font-normal text-muted-foreground">({version}; flags, not corrections)</span>
      </h5>
      {flags.length ? (
        <ul className="flex flex-col gap-1 text-sm">
          {flags.map((f) => (
            <li key={`${f.code}-${f.subject}`} className="flex items-start gap-2">
              <Badge variant={f.severity === "blocking" ? "destructive" : "warning"}>
                {f.severity === "blocking" ? "No average spans this" : "Unusual"}
              </Badge>
              <span>{f.message}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">No unusual year or possible structural break in the years checked.</p>
      )}
    </section>
  );
}

/**
 * The discounted cash flow on each free cash flow base: the primary one (the model's
 * value, fixed by policy) and the alternatives, shown for comparison only, with the
 * checks on their years and, for a chosen base, its periods, comparability, present
 * values and sensitivity. Nothing for a run made before the bases.
 */
export function DcfBases({ run }: { run: ValuationModelRun }) {
  const [selected, setSelected] = useState<FcfBaseMethod | null>(null);
  const dcf = run.results.filter((r) => r.model === "dcf" && r.fcf_base);
  const bases = [...new Map(dcf.map((r) => [r.fcf_base!.method, r.fcf_base!])).values()];
  if (!bases.length) return null;
  const scenarios = SCENARIOS.filter((s) => dcf.some((r) => r.scenario === s));
  const flags = [...new Map(bases.flatMap((b) => b.flags).map((f) => [`${f.code}-${f.subject}`, f])).values()];
  const chosen = bases.find((b) => b.method === selected);
  const table = run.sensitivities.find((t) => t.model === "dcf" && t.base_method === selected);

  return (
    <section aria-label="Free cash flow bases" className="flex flex-col gap-3">
      <h4 className="text-sm font-medium">Discounted cash flow: free cash flow bases</h4>
      <p className="text-sm text-muted-foreground">
        The discounted cash flow&apos;s value is the one on the primary base, set by policy {bases[0]!.policy_version}, never
        by which value is higher or lower. The other bases are alternative estimates, for comparison only.
      </p>
      <div>
        <Table framed aria-label="Free cash flow bases">
          <TableHeader>
            <TableRow>
              <TableHead>Base</TableHead>
              <TableHead>Periods</TableHead>
              <TableHead className="text-right">Free cash flow</TableHead>
              {scenarios.map((s) => (
                <TableHead key={s} className="text-right">
                  {SCENARIO_NAMES[s]}
                </TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {bases.map((base) => {
              const values = dcf.filter((r) => r.fcf_base!.method === base.method);
              const blocked = values.every((v) => v.status !== "computed");
              return (
                <TableRow key={base.method}>
                  <TableCell>
                    <span className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => setSelected(selected === base.method ? null : base.method)}
                        aria-pressed={selected === base.method}
                        title={base.formula}
                        className="rounded px-1 text-left underline-offset-2 hover:underline aria-pressed:bg-muted"
                      >
                        {base.name}
                      </button>
                      <Badge variant={base.primary ? "default" : "muted"}>{base.primary ? "Primary" : "Alternative"}</Badge>
                    </span>
                  </TableCell>
                  <TableCell className="text-muted-foreground">{base.label}</TableCell>
                  <TableCell className="text-right tabular-nums">
                    {base.amount === null ? (
                      "—"
                    ) : (
                      <FigureText provisional={base.provisional}>{formatMoney(base.amount, run.currency)}</FigureText>
                    )}
                  </TableCell>
                  {blocked ? (
                    <TableCell colSpan={scenarios.length} className="text-xs text-muted-foreground">
                      Blocked: {values[0]?.reason ?? base.reason}
                    </TableCell>
                  ) : (
                    scenarios.map((s) => {
                      const value = values.find((v) => v.scenario === s);
                      return (
                        <TableCell key={s} className="text-right tabular-nums">
                          {value ? <PerShare value={value} currency={run.currency} /> : null}
                        </TableCell>
                      );
                    })
                  )}
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      </div>
      <Checks flags={flags} version={bases[0]!.checks_version} />
      {chosen ? (
        <section aria-label="Free cash flow base details" className="flex flex-col gap-3 rounded-lg border border-info/20 bg-info-soft/50 p-4">
          <h5 className="text-sm font-medium">{chosen.name}</h5>
          <p className="text-sm">{chosen.selection}.</p>
          <p className="text-xs text-muted-foreground">Free cash flow = {chosen.formula}.</p>
          {chosen.normalized_margin !== null && chosen.trailing_revenue !== null ? (
            <p className="text-sm">
              Normalised margin {formatMetric(chosen.normalized_margin, "ratio", null)} of revenue{" "}
              {formatMoney(chosen.trailing_revenue, run.currency)}.
            </p>
          ) : null}
          {chosen.reason ? <p className="text-sm text-muted-foreground">Blocked: {chosen.reason}</p> : null}
          <Periods base={chosen} currency={run.currency} />
          <Comparability base={chosen} />
          <Breakdown values={dcf.filter((r) => r.fcf_base!.method === chosen.method)} currency={run.currency} />
          {table ? <SensitivityTable table={table} name={`Discounted cash flow, ${chosen.name.toLowerCase()}`} currency={run.currency} /> : null}
        </section>
      ) : null}
    </section>
  );
}
