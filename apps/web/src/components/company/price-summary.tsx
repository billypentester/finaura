"use client";

import type { PriceList } from "@finura/shared-types";
import { TriangleAlert } from "lucide-react";

import { Stat, StatGrid } from "@/components/stat";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { chartPrices, latestFinalPrice, monthsBefore, priceAge, priceRange, provisionalPrice } from "@/lib/analysis";
import { formatDate, formatDateTime, formatDecimal, formatMoney } from "@/lib/format";

import { PriceChart } from "./price-chart";

/** The lowest and highest close of the last year, or of all stored prices when they cover less. */
function YearRange({ data }: { data: PriceList }) {
  const year = chartPrices(data.items, 12);
  const range = priceRange(year);
  const first = year[0];
  const last = year.at(-1);
  if (!range || !first || !last) return null;
  // A full year only when stored prices reach back past the window's start.
  const from = monthsBefore(last.trade_date, 12);
  const fullYear = data.items.some((p) => p.trade_date < from);
  return (
    <Stat
      label={fullYear ? "52-week range" : "Range"}
      value={
        <>
          {formatDecimal(range.low.price, 2, 2)}
          <span className="px-1 font-normal text-muted-foreground">–</span>
          {formatDecimal(range.high.price, 2, 2)}
        </>
      }
      detail={fullYear ? `${last.currency}, closes` : `${last.currency}, since ${formatDate(first.trade_date)}`}
    />
  );
}

/** Today in this browser's time zone, as an ISO date. */
function today(): string {
  return new Date().toLocaleDateString("en-CA");
}

/** Latest close, today's provisional price, market cap and range, then a chart, with the source attribution. */
export function PriceSummary({ data, chart = true }: { data: PriceList; chart?: boolean }) {
  const close = latestFinalPrice(data.items);
  const intraday = provisionalPrice(data.items);
  if (!close && !intraday) {
    return <p className="text-sm text-muted-foreground">No prices are stored for {data.symbol} yet.</p>;
  }
  const age = priceAge(data.items, today());
  return (
    <div className="flex flex-col gap-4">
      {close && age?.stale ? (
        <Alert variant="warning">
          <TriangleAlert />
          <AlertTitle>Prices may be stale</AlertTitle>
          <AlertDescription>
            The latest stored close is from {formatDate(close.trade_date)}, {age.days} days ago. Refresh prices to
            fetch newer ones; valuations use the latest stored close.
          </AlertDescription>
        </Alert>
      ) : null}
      <StatGrid>
        {close ? (
          <Stat
            label="Last close"
            value={`${close.currency} ${formatDecimal(close.price, 2, 2)}`}
            detail={`Final, ${formatDate(close.trade_date)}`}
          />
        ) : null}
        {intraday ? (
          <Stat
            label="Today"
            value={`${intraday.currency} ${formatDecimal(intraday.price, 2, 2)}`}
            detail={
              <span className="flex flex-wrap items-center gap-1.5">
                {formatDate(intraday.trade_date)} <Badge variant="warning">may be intraday</Badge>
              </span>
            }
          />
        ) : null}
        {close?.market_cap ? (
          <Stat
            label="Market cap"
            value={formatMoney(close.market_cap, close.currency, "billions", 1)}
            detail={`At the close, ${formatDate(close.trade_date)}`}
          />
        ) : null}
        <YearRange data={data} />
      </StatGrid>
      {chart ? <PriceChart prices={data.items} /> : null}
      <p className="text-xs text-muted-foreground">
        {data.attribution ?? data.source}
        {close ? ` · retrieved ${formatDateTime(close.retrieved_at)}` : null}
      </p>
    </div>
  );
}
