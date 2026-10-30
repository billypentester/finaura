import type { Column, Statement, StatementCell } from "@finura/shared-types";

export interface KeyFigure {
  key: string;
  label: string;
  /** One per column; null when the statement has no figure for that period. */
  cells: (StatementCell | null)[];
}

/**
 * Selected lines from several statements, aligned on period end: the most
 * recent ``periods`` dates any of them covers. Balance-sheet lines line up
 * with the flows of the period they close.
 */
export function keyFigures(
  statements: Statement[],
  keys: readonly string[],
  periods: number,
): { columns: Column[]; rows: KeyFigure[] } {
  const byEnd = new Map<string, Column>();
  for (const statement of statements) {
    for (const column of statement.columns) {
      // Prefer a flow period's label ("FY2025") over a balance date's.
      if (!byEnd.has(column.period_end) || column.period_type !== "instant") byEnd.set(column.period_end, column);
    }
  }
  const columns = [...byEnd.values()]
    .sort((a, b) => b.period_end.localeCompare(a.period_end))
    .slice(0, periods);

  const rows = keys.flatMap((key) => {
    for (const statement of statements) {
      const line = statement.sections.flatMap((s) => s.lines).find((l) => l.key === key);
      if (!line) continue;
      const cells = columns.map((column) => {
        const index = statement.columns.findIndex((c) => c.period_end === column.period_end);
        return index === -1 ? null : (line.cells[index] ?? null);
      });
      return [{ key, label: line.label, cells }];
    }
    return [];
  });
  return { columns, rows };
}
