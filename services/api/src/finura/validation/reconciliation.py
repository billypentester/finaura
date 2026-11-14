"""Arithmetic reconciliation of statement totals within one document.

A passing check means the extracted numbers are consistent with each other;
it does not prove they were read correctly or that the document is genuine.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any

from finura.financials.enums import PeriodType, StatementScope, StatementType
from finura.normalization.normalizer import NormalizedCandidate
from finura.validation.issues import Severity


class CheckStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"


CHECK_STATEMENTS: dict[str, StatementType] = {
    "balance_sheet_totals": StatementType.FINANCIAL_POSITION,
    "assets_sections": StatementType.FINANCIAL_POSITION,
    "equity_and_liabilities_sections": StatementType.FINANCIAL_POSITION,
    "balance_sheet_components": StatementType.FINANCIAL_POSITION,
    "gross_profit": StatementType.PROFIT_OR_LOSS,
    "cash_movement": StatementType.CASH_FLOWS,
}
"""The statement each check is about (stored results name only the check)."""


@dataclass(frozen=True)
class ReconciliationResult:
    check: str
    description: str
    scope: StatementScope
    period_end: date
    status: CheckStatus
    left: Decimal
    right: Decimal
    tolerance: Decimal
    severity: Severity
    """Severity of the issue raised on the involved candidates if the check fails."""
    involved: tuple[NormalizedCandidate, ...]

    @property
    def difference(self) -> Decimal:
        return self.left - self.right

    def to_json(self) -> dict[str, Any]:
        return {
            "check": self.check,
            "description": self.description,
            "scope": self.scope.value,
            "period_end": self.period_end.isoformat(),
            "status": self.status.value,
            "left": str(self.left),
            "right": str(self.right),
            "difference": str(self.difference),
            "tolerance": str(self.tolerance),
        }


_Key = tuple[StatementType, StatementScope, PeriodType, date | None, date]


def _usable(
    candidates: Iterable[NormalizedCandidate],
) -> dict[_Key, dict[str, NormalizedCandidate]]:
    """Index unambiguous values by statement group and concept."""
    groups: dict[_Key, dict[str, list[NormalizedCandidate]]] = {}
    for c in candidates:
        if (
            c.identity() is None
            or c.normalized_value is None
            or c.concept is None
            or c.statement_type is None
            or c.statement_scope is None
            or c.period_type is None
            or c.period_end is None
        ):
            continue
        key = (c.statement_type, c.statement_scope, c.period_type, c.period_start, c.period_end)
        groups.setdefault(key, {}).setdefault(c.concept, []).append(c)
    # Concepts read more than once with different values are conflicts, not inputs.
    return {
        key: {
            concept: found[0]
            for concept, found in concepts.items()
            if len({f.normalized_value for f in found}) == 1
        }
        for key, concepts in groups.items()
    }


def _tolerance(terms: Iterable[NormalizedCandidate]) -> Decimal:
    # Each printed figure is rounded to one unit of its scale.
    terms = list(terms)
    return max(t.original_scale or Decimal(1) for t in terms) * len(terms)


def _result(
    *,
    check: str,
    description: str,
    key: _Key,
    left_terms: list[NormalizedCandidate],
    right_terms: list[NormalizedCandidate],
    severity: Severity,
) -> ReconciliationResult:
    left = sum((t.normalized_value or Decimal(0) for t in left_terms), Decimal(0))
    right = sum((t.normalized_value or Decimal(0) for t in right_terms), Decimal(0))
    involved = (*left_terms, *right_terms)
    tolerance = _tolerance(involved)
    return ReconciliationResult(
        check=check,
        description=description,
        scope=key[1],
        period_end=key[4],
        status=CheckStatus.PASSED if abs(left - right) <= tolerance else CheckStatus.FAILED,
        left=left,
        right=right,
        tolerance=tolerance,
        severity=severity,
        involved=involved,
    )


def reconcile(candidates: list[NormalizedCandidate]) -> list[ReconciliationResult]:
    groups = _usable(candidates)
    results: list[ReconciliationResult] = []
    for key, by_concept in groups.items():
        statement_type = key[0]

        def has(*concepts: str, values: dict[str, NormalizedCandidate] = by_concept) -> bool:
            return all(c in values for c in concepts)

        if statement_type is StatementType.FINANCIAL_POSITION:
            if has("total_assets", "total_equity_and_liabilities"):
                results.append(
                    _result(
                        check="balance_sheet_totals",
                        description="total assets = total equity and liabilities",
                        key=key,
                        left_terms=[by_concept["total_assets"]],
                        right_terms=[by_concept["total_equity_and_liabilities"]],
                        severity=Severity.ERROR,
                    )
                )
            if has("total_assets", "total_non_current_assets", "total_current_assets"):
                results.append(
                    _result(
                        check="assets_sections",
                        description="total assets = non-current assets + current assets",
                        key=key,
                        left_terms=[by_concept["total_assets"]],
                        right_terms=[
                            by_concept["total_non_current_assets"],
                            by_concept["total_current_assets"],
                        ],
                        severity=Severity.ERROR,
                    )
                )
            if has(
                "total_equity_and_liabilities",
                "total_equity",
                "total_non_current_liabilities",
                "total_current_liabilities",
            ):
                # A warning, not an error: some statements print an item between
                # equity and liabilities (FFC: share in revaluation reserve of associates).
                results.append(
                    _result(
                        check="equity_and_liabilities_sections",
                        description="total equity and liabilities = equity + non-current "
                        "liabilities + current liabilities",
                        key=key,
                        left_terms=[by_concept["total_equity_and_liabilities"]],
                        right_terms=[
                            by_concept["total_equity"],
                            by_concept["total_non_current_liabilities"],
                            by_concept["total_current_liabilities"],
                        ],
                        severity=Severity.WARNING,
                    )
                )
            if has("total_assets", "total_equity", "total_liabilities"):
                results.append(
                    _result(
                        check="balance_sheet_components",
                        description="total assets = total equity + total liabilities",
                        key=key,
                        left_terms=[by_concept["total_assets"]],
                        right_terms=[by_concept["total_equity"], by_concept["total_liabilities"]],
                        severity=Severity.ERROR,
                    )
                )
        if statement_type is StatementType.PROFIT_OR_LOSS and has(
            "revenue", "cost_of_sales", "gross_profit"
        ):
            # Cost of sales is printed in parentheses, so it is already negative.
            results.append(
                _result(
                    check="gross_profit",
                    description="revenue + cost of sales (negative) = gross profit",
                    key=key,
                    left_terms=[by_concept["revenue"], by_concept["cost_of_sales"]],
                    right_terms=[by_concept["gross_profit"]],
                    severity=Severity.WARNING,
                )
            )
        if statement_type is StatementType.CASH_FLOWS and has("net_change_in_cash"):
            results.extend(
                _cash_check(
                    key,
                    by_concept["net_change_in_cash"],
                    groups,
                    by_concept.get("effect_of_exchange_rate_changes"),
                )
            )
    return results


def _cash_check(
    key: _Key,
    change: NormalizedCandidate,
    groups: dict[_Key, dict[str, NormalizedCandidate]],
    exchange_effect: NormalizedCandidate | None = None,
) -> list[ReconciliationResult]:
    _, scope, _, start, end = key
    if start is None:
        return []
    instant = (StatementType.CASH_FLOWS, scope, PeriodType.INSTANT, None)
    opening = groups.get((*instant, start - timedelta(days=1)), {}).get(
        "cash_and_cash_equivalents_opening"
    )
    closing = groups.get((*instant, end), {}).get("cash_and_cash_equivalents_closing")
    if opening is None or closing is None:
        return []
    return [
        _result(
            check="cash_movement",
            description="opening cash + net change in cash"
            + (" + exchange rate effect" if exchange_effect else "")
            + " = closing cash",
            key=key,
            left_terms=[opening, change, *([exchange_effect] if exchange_effect else [])],
            right_terms=[closing],
            severity=Severity.ERROR,
        )
    ]
