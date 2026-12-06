import type { Sensitivity, ValuationModelValue, ValuationScenario } from "@finura/shared-types";
import { cn } from "cn";

import { FigureText } from "@/components/evidence/figure";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatDecimal, formatMetric, formatMoney } from "@/lib/format";

export const SCENARIOS: ValuationScenario[] = ["bear", "base", "bull"];
export const SCENARIO_NAMES: Record<ValuationScenario, string> = { bear: "Bear", base: "Base", bull: "Bull" };

/** One case's value per share against the run's price, or "blocked" with the reason on hover. */
export function PerShare({ value, currency }: { value: ValuationModelValue; currency: string }) {
  if (value.status !== "computed" || value.value_per_share === null) {
    return (
      <span className="text-xs text-muted-foreground" title={value.reason ?? undefined}>
        blocked
      </span>
    );
  }
  return (
    <span className="flex flex-col items-end">
      <FigureText provisional={value.provisional} className="font-medium">
        {currency} {formatDecimal(value.value_per_share, 2, 2)}
      </FigureText>
      {value.difference_to_price !== null ? (
        <span className="text-xs text-muted-foreground">
          {formatMetric(value.difference_to_price, "ratio", null)} against the price
        </span>
      ) : null}
    </span>
  );
}

/** The terminal value's share of the present value, as the engine's two amounts give it. */
function terminalShare(forecast: string, terminal: string): string {
  const total = Number(forecast) + Number(terminal);
  return total > 0 ? `${formatDecimal(String((Number(terminal) / total) * 100), 1, 1)}%` : "—";
}

/** Per case: the base grown, the present values of the forecast years and of the terminal value. */
export function Breakdown({ values, currency }: { values: ValuationModelValue[]; currency: string }) {
  const computed = values.filter((v) => v.breakdown);
  if (!computed.length) return null;
  return (
    <Table framed aria-label="Present values by case">
      <TableHeader>
        <TableRow>
          <TableHead>Scenario</TableHead>
          <TableHead className="text-right">Base amount</TableHead>
          <TableHead className="text-right">Forecast years (present value)</TableHead>
          <TableHead className="text-right">Terminal value (present value)</TableHead>
          <TableHead className="text-right">Terminal value share</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {computed.map((v) => (
          <TableRow key={v.scenario}>
            <TableCell>{SCENARIO_NAMES[v.scenario]}</TableCell>
            {[v.breakdown!.base, v.breakdown!.present_value_forecast, v.breakdown!.present_value_terminal].map((amount, i) => (
              <TableCell key={i} className="text-right tabular-nums">
                {v.model === "dcf" ? formatMoney(amount, currency) : `${currency} ${formatDecimal(amount, 2, 2)}`}
              </TableCell>
            ))}
            <TableCell className="text-right tabular-nums">
              {terminalShare(v.breakdown!.present_value_forecast, v.breakdown!.present_value_terminal)}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

/** Shading from the lowest to the highest value in a sensitivity grid; values compared as numbers only to shade. */
function shade(cell: string | null, low: number, high: number): string | undefined {
  if (cell === null || high <= low) return undefined;
  const share = (Number(cell) - low) / (high - low);
  return `color-mix(in oklch, var(--info) ${Math.round(4 + share * 20)}%, transparent)`;
}

/**
 * How the base case moves with the cost of equity and terminal growth: not a
 * valuation. Darker cells are higher values; the base case is outlined.
 */
export function SensitivityTable({
  table,
  name,
  currency,
  price,
}: {
  table: Sensitivity;
  name: string;
  currency: string;
  /** The run's price, named in the caption for reference. */
  price?: string;
}) {
  const middle = Math.floor(table.cost_of_equity.length / 2);
  const numbers = table.values.flat().flatMap((cell) => (cell === null ? [] : [Number(cell)]));
  const low = Math.min(...numbers);
  const high = Math.max(...numbers);
  return (
    <div className="flex flex-col gap-2">
      <h5 className="text-sm font-medium">
        {name}: value per share, base case{" "}
        <span className="font-normal text-muted-foreground">(sensitivity, not a valuation estimate)</span>
      </h5>
      <Table framed aria-label={`${name} sensitivity`}>
        <TableHeader>
          <TableRow>
            <TableHead>Cost of equity ↓ / terminal growth →</TableHead>
            {table.terminal_growth_rate.map((growth) => (
              <TableHead key={growth} className="text-right">
                {formatMetric(growth, "ratio", null)}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {table.cost_of_equity.map((rate, row) => (
            <TableRow key={rate} className="hover:bg-transparent">
              <TableCell className="text-xs font-medium text-muted-foreground">{formatMetric(rate, "ratio", null)}</TableCell>
              {table.values[row]!.map((cell, column) => (
                <TableCell
                  key={column}
                  style={{ backgroundColor: shade(cell, low, high) }}
                  className={cn(
                    "text-right tabular-nums",
                    row === middle && column === middle && "font-semibold ring-2 ring-foreground/60 ring-inset",
                  )}
                >
                  {cell === null ? "—" : `${currency} ${formatDecimal(cell, 2, 2)}`}
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <p className="text-xs text-muted-foreground">
        Darker cells are higher values; the outlined cell is the base case. — where the cost of equity is not above
        terminal growth, so no value is defined.
        {price ? ` The run's price is ${currency} ${formatDecimal(price, 2, 2)}.` : ""}
      </p>
    </div>
  );
}
