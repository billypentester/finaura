import type { FactUnit, MetricUnit, PeriodType } from "@finura/shared-types";

/*
 * The API sends decimals as strings. They are formatted without converting to
 * a float: scaling shifts the decimal point in the string, and Intl formats
 * numeric strings exactly.
 */

// The API's decimals are Python Decimal strings, which use an exponent for some
// values (a zero rounded to ten places is "0E-10").
const DECIMAL = /^(-?)(\d+)(?:\.(\d+))?(?:[eE]([+-]?\d+))?$/;
const LOCALE = "en-US";

/** Multiply a decimal string by 10^power (negative powers divide), exactly. */
export function shiftDecimal(value: string, power: number): string {
  const match = DECIMAL.exec(value.trim());
  if (!match) throw new Error(`not a decimal: ${value}`);
  const [, sign = "", whole = "", fraction = "", exponent = "0"] = match;
  let digits = whole + fraction;
  let point = whole.length + power + Number(exponent);
  if (point <= 0) {
    digits = "0".repeat(1 - point) + digits;
    point = 1;
  } else if (point > digits.length) {
    digits += "0".repeat(point - digits.length);
  }
  const integer = digits.slice(0, point).replace(/^0+(?=\d)/, "");
  const decimals = digits.slice(point).replace(/0+$/, "");
  const isZero = /^0*$/.test(integer + decimals);
  return `${isZero ? "" : sign}${integer}${decimals ? `.${decimals}` : ""}`;
}

export function formatDecimal(value: string, fractionDigits = 2, minimumFractionDigits = 0): string {
  return new Intl.NumberFormat(LOCALE, {
    maximumFractionDigits: fractionDigits,
    minimumFractionDigits: Math.min(minimumFractionDigits, fractionDigits),
    roundingMode: "halfEven",
  }).format(value as Intl.StringNumericLiteral);
}

export type MoneyScale = "units" | "thousands" | "millions" | "billions";

const SCALE_POWER: Record<MoneyScale, number> = { units: 0, thousands: 3, millions: 6, billions: 9 };
const SCALE_SUFFIX: Record<MoneyScale, string> = { units: "", thousands: "k", millions: "m", billions: "bn" };

export function formatMoney(
  value: string,
  currency: string | null,
  scale: MoneyScale = "millions",
  fractionDigits = 1,
): string {
  const scaled = formatDecimal(shiftDecimal(value, -SCALE_POWER[scale]), fractionDigits, fractionDigits);
  return `${currency ? `${currency} ` : ""}${scaled}${SCALE_SUFFIX[scale]}`;
}

/** Ratios are shown as percentages, "times" metrics with a × sign. */
export function formatMetric(value: string, unit: MetricUnit, currency: string | null): string {
  switch (unit) {
    case "ratio":
      return `${formatDecimal(shiftDecimal(value, 2), 2, 2)}%`;
    case "times":
      return `${formatDecimal(value, 2, 2)}×`;
    case "monetary":
      return formatMoney(value, currency);
  }
}

/** A fact or statement value in its unit: money in millions, per-share amounts in rupees. */
export function formatFactValue(value: string, unit: FactUnit): string {
  switch (unit) {
    case "monetary":
      return formatMoney(value, null);
    case "monetary_per_share":
      return formatDecimal(value, 2, 2);
    case "percent":
      return `${formatDecimal(value, 2)}%`;
    default:
      return formatDecimal(value, 4);
  }
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2026-09-30" → "30 Sep 2026", without time-zone conversion. */
export function formatDate(iso: string): string {
  const [year, month, day] = iso.slice(0, 10).split("-");
  const name = MONTHS[Number(month) - 1];
  return name && day && year ? `${Number(day)} ${name} ${year}` : iso;
}

export function formatDateTime(iso: string): string {
  return new Intl.DateTimeFormat(LOCALE, { dateStyle: "medium", timeStyle: "short" }).format(
    new Date(iso),
  );
}

const PERIOD_LABELS: Record<PeriodType, string> = {
  instant: "As at",
  quarter: "Quarter to",
  year_to_date: "Year to date",
  annual: "Year to",
};

export function formatPeriod(periodType: PeriodType | null, periodEnd: string | null): string {
  if (!periodEnd) return "—";
  return periodType ? `${PERIOD_LABELS[periodType]} ${formatDate(periodEnd)}` : formatDate(periodEnd);
}

/** "profit_or_loss" → "Profit or loss". */
export function humanize(key: string): string {
  const words = key.replaceAll(".", " ").replaceAll("_", " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${formatDecimal(String(bytes / 1024), 1)} KB`;
  return `${formatDecimal(String(bytes / (1024 * 1024)), 1)} MB`;
}
