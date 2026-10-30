"use client";

import type { PriceList } from "@finura/shared-types";

import { Badge } from "@/components/ui/badge";
import { latestFinalPrice, provisionalPrice } from "@/lib/analysis";
import { formatDate, formatDateTime, formatDecimal, formatMoney } from "@/lib/format";

import { PriceChart } from "./price-chart";

/** Latest close, today's provisional price and a chart, with the source attribution. */
export function PriceSummary({ data, chart = true }: { data: PriceList; chart?: boolean }) {
  const close = latestFinalPrice(data.items);
  const intraday = provisionalPrice(data.items);
  if (!close && !intraday) {
    return <p className="text-sm text-muted-foreground">No prices are stored for {data.symbol} yet.</p>;
  }
  return (
    <div className="flex flex-col gap-3">
      <dl className="flex flex-wrap gap-x-8 gap-y-3">
        {close ? (
          <div className="flex flex-col gap-0.5">
            <dt className="text-xs text-muted-foreground">Last close · {formatDate(close.trade_date)}</dt>
            <dd className="text-2xl font-semibold tabular-nums">
              {close.currency} {formatDecimal(close.price, 2, 2)}
            </dd>
          </div>
        ) : null}
        {intraday ? (
          <div className="flex flex-col gap-0.5">
            <dt className="flex items-center gap-1.5 text-xs text-muted-foreground">
              {formatDate(intraday.trade_date)} <Badge variant="outline">may be intraday</Badge>
            </dt>
            <dd className="text-lg tabular-nums">
              {intraday.currency} {formatDecimal(intraday.price, 2, 2)}
            </dd>
          </div>
        ) : null}
        {close?.market_cap ? (
          <div className="flex flex-col gap-0.5">
            <dt className="text-xs text-muted-foreground">Market cap at close</dt>
            <dd className="text-lg tabular-nums">{formatMoney(close.market_cap, close.currency, "billions", 1)}</dd>
          </div>
        ) : null}
      </dl>
      {chart ? <PriceChart prices={data.items} /> : null}
      <p className="text-xs text-muted-foreground">
        {data.attribution ?? data.source}
        {close ? ` · retrieved ${formatDateTime(close.retrieved_at)}` : null}
      </p>
    </div>
  );
}
