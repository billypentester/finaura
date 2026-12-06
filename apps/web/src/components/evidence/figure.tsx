import { cn } from "cn";
import type { ReactNode } from "react";

/*
 * One visual language for where a figure comes from, used by every table:
 * a verified fact (or a calculation from verified facts) is plain ink; a
 * provisional figure, using third-party data, is italic amber and marked †;
 * an unavailable one is a muted dash. Valuation adds the owner's assumptions
 * (blue) and the estimates calculated from all of these.
 */

/** Classes for a figure the owner entered as an assumption. */
export const ASSUMPTION = "text-info";

/** Classes for a provisional (third-party) figure. */
export const PROVISIONAL = "text-warning italic";

/** The † after a provisional figure. */
export function ProvisionalMark({ label = "provisional, third-party" }: { label?: string }) {
  return (
    <sup aria-label={label} className="ml-px font-normal not-italic">
      †
    </sup>
  );
}

/** A figure that is provisional or not, with the † when it is. */
export function FigureText({
  provisional,
  label,
  children,
  className,
}: {
  provisional: boolean;
  label?: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <span className={cn(provisional && PROVISIONAL, className)}>
      {children}
      {provisional ? <ProvisionalMark label={label} /> : null}
    </span>
  );
}

export function Unavailable({ title }: { title?: string }) {
  return (
    <span className="text-muted-foreground/70" title={title}>
      —
    </span>
  );
}

/**
 * The key under a table. Each entry explains one mark as it applies to that
 * table; omit an entry to leave it out.
 */
export function FigureLegend({
  verified,
  provisional,
  unavailable,
  assumption,
  estimate,
  children,
}: {
  verified?: ReactNode;
  provisional?: ReactNode;
  unavailable?: ReactNode;
  assumption?: ReactNode;
  estimate?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1 text-xs text-muted-foreground">
      <ul className="flex flex-wrap gap-x-5 gap-y-1">
        {verified ? (
          <li className="flex items-baseline gap-1.5">
            <span aria-hidden className="inline-block size-2 translate-y-[-1px] rounded-full bg-foreground" />
            {verified}
          </li>
        ) : null}
        {provisional ? (
          <li className="flex items-baseline gap-1.5">
            <span aria-hidden className={cn(PROVISIONAL, "font-medium")}>
              †
            </span>
            {provisional}
          </li>
        ) : null}
        {assumption ? (
          <li className="flex items-baseline gap-1.5">
            <span aria-hidden className="inline-block size-2 translate-y-[-1px] rounded-sm bg-info" />
            {assumption}
          </li>
        ) : null}
        {estimate ? (
          <li className="flex items-baseline gap-1.5">
            <span aria-hidden className="inline-block size-2 translate-y-[-1px] rounded-full border border-foreground" />
            {estimate}
          </li>
        ) : null}
        {unavailable ? (
          <li className="flex items-baseline gap-1.5">
            <span aria-hidden>—</span>
            {unavailable}
          </li>
        ) : null}
      </ul>
      {children}
    </div>
  );
}
