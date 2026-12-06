"""The fact sheet: the company brief as compact text a small local model can read.

Only the brief's own figures appear, rounded for reading: amounts in PKR
millions, per-share values and multiples to two decimals, ratios as
percentages. The statements keep their subtotals, totals and a few key lines,
for the most recent columns only. The valuation says the period of every
multiple and model base, the assumptions each case used, the models' inputs,
present values and sensitivity, so the model can explain them without working
anything out. A 4B model on a CPU reads about 50 tokens a second, and much
slower when the machine is busy, so the sheet stays near 3,000 tokens.

Every figure written is also recorded in the sheet's index (``chat.figures``),
with what it measures, for the answer checker.
"""

import re
from collections.abc import Iterable
from datetime import timedelta
from decimal import Decimal

from finura.briefs.schemas import (
    BriefLine,
    BriefMetric,
    BriefModelInput,
    BriefModelValue,
    BriefStatement,
    BriefValuationItem,
    BriefValue,
    CompanyBriefRead,
    ValueBasis,
)
from finura.calculations.definitions import MetricUnit
from finura.calculations.engine import MetricStatus
from finura.chat.figures import (
    MODEL_SUBJECTS,
    VALUATION_SUBJECTS,
    Direction,
    FactSheet,
    SheetFigure,
    SheetUnit,
    figure_period_tokens,
    metric_subjects,
    statement_subjects,
)
from finura.dividends.analysis import Attribution
from finura.dividends.schemas import DividendAnalysisRead
from finura.financials.enums import FactUnit
from finura.financials.fiscal import Frequency
from finura.financials.statements import TEMPLATES, Emphasis, StatementKind
from finura.valuation.fcf import BaseMethod, Severity
from finura.valuation.intrinsic import MODEL_NAMES, Model, Scenario
from finura.valuation.schemas import (
    EnteredPayoutRead,
    ModelAssumptions,
    ModelRunAssumptionsRead,
    ModelStalenessRead,
    PayoutProvenanceRead,
    ScenarioAssumptionsInput,
    SensitivityRead,
)

NO_INTRINSIC_VALUE = (
    "Intrinsic value per share: none yet. No discounted cash flow or dividend discount run is "
    "stored for these statements. Finura calculates both (bear, base and bull cases) with the "
    "market-default assumptions or the owner's own, from the company's Valuation tab."
)
MODEL_METHODS = {
    Model.DCF: (
        "Method: grows one fiscal year's free cash flow (operating cash flow + capital "
        "expenditure) at the growth rate for the forecast years, then at the terminal growth "
        "rate for ever, discounted at the cost of equity, divided by shares in issue. Cash and "
        "investments are not added, and one unusual year moves the value a lot."
    ),
    Model.DDM: (
        "Method: grows a base dividend of trailing-twelve-month EPS x the payout ratio the same "
        "way, discounted at the cost of equity. The base is not the dividend actually paid."
    ),
}
STALE_RUN = " (out of date: the price or inputs changed after this run)"
SENSITIVITY_NOTE = "how the base case moves with one assumption; no cell is a fair value"
PEER_KEYS = ("pe_trailing", "price_to_book", "dividend_yield_trailing", "ev_to_ebitda")
# Today's multiple, the same multiple at past fiscal year ends, and its name.
Compared = tuple[str, str, str]
COMPARED: tuple[Compared, ...] = (
    ("pe_trailing", "pe_last_fiscal_year", "P/E (trailing twelve months)"),
    ("price_to_book", "price_to_book", "Price to book"),
    ("dividend_yield_trailing", "dividend_yield_trailing", "Dividend yield (trailing)"),
)
THIRD_PARTY = "[3p]"
PROVISIONAL = "[prov]"
MILLION = Decimal(1_000_000)
# Most recent columns kept per statement and frequency.
COLUMNS = {
    (StatementKind.INCOME_STATEMENT, Frequency.ANNUAL): 5,
    (StatementKind.INCOME_STATEMENT, Frequency.QUARTERLY): 4,
    (StatementKind.BALANCE_SHEET, Frequency.ANNUAL): 2,
    (StatementKind.BALANCE_SHEET, Frequency.QUARTERLY): 1,
    (StatementKind.CASH_FLOW, Frequency.ANNUAL): 5,
    (StatementKind.CASH_FLOW, Frequency.QUARTERLY): 1,
}
# Line items kept besides subtotals and totals.
KEY_ITEMS = frozenset(
    {
        "revenue",
        "finance_costs",
        "eps_basic",
        "cash_and_bank_balances",
        "short_term_investments",
        "long_term_borrowings",
        "short_term_borrowings",
        "capital_expenditure",
        "dividends_paid",
    }
)
_FACT_UNITS = {
    FactUnit.MONETARY: SheetUnit.PKR_MILLIONS,
    FactUnit.MONETARY_PER_SHARE: SheetUnit.PKR,
    FactUnit.SHARES: SheetUnit.SHARES_MILLIONS,
    FactUnit.PERCENT: SheetUnit.PERCENT,
}
_METRIC_UNITS = {
    MetricUnit.RATIO: SheetUnit.PERCENT,
    MetricUnit.TIMES: SheetUnit.TIMES,
    MetricUnit.MONETARY: SheetUnit.PKR_MILLIONS,
}


STALE_AFTER = timedelta(days=366)
"""A metric whose latest value is older than this, before the newest one, is listed apart."""
PERIOD_LABELS = (
    "Period labels: FY2026 is the fiscal year ending in 2026; Q1 to Q4 is that quarter alone; "
    "6M and 9M are the six or nine months to the quarter's end (cumulative). A balance-sheet "
    "column is the date the period ends."
)


def _concept_labels() -> dict[str, str]:
    """Each concept's statement line name; the first line that reports it."""
    labels: dict[str, str] = {"eps_trailing_twelve_months": "trailing-twelve-month EPS"}
    for template in TEMPLATES.values():
        for section in template.sections:
            for line in section.lines:
                for concept in line.concepts:
                    labels.setdefault(concept, line.label[0].lower() + line.label[1:])
    return labels


_LABELS = _concept_labels()
_CONCEPT = re.compile(r"\b[a-z]+(?:_[a-z0-9]+)+\b")
_PERIOD = re.compile(r"\b(annual|quarter|year_to_date) (\S+)\.\.(\d{4}-\d{2}-\d{2})")
_PERIOD_WORDING = {
    "annual": "for the year to {end}",
    "quarter": "for the quarter to {end}",
    "year_to_date": "for {start} to {end}",
}
_WRITTEN_NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


def plain_reason(reason: str) -> str:
    """A calculation's reason in words: line names for concept keys, periods spelled out."""
    text = _PERIOD.sub(lambda m: _PERIOD_WORDING[m[1]].format(start=m[2], end=m[3]), reason)
    return _CONCEPT.sub(lambda m: _LABELS.get(m[0], m[0].replace("_", " ")), text)


def _fixed(value: Decimal, places: int) -> str:
    return f"{value:,.{places}f}"


def amount(value: Decimal, unit: FactUnit) -> str:
    """A statement figure as the sheet writes it."""
    if unit is FactUnit.MONETARY:
        return _fixed(value / MILLION, 1)
    if unit is FactUnit.SHARES:
        return f"{_fixed(value / MILLION, 1)}m shares"
    if unit is FactUnit.PERCENT:
        return f"{_fixed(value, 2)}%"
    return _fixed(value, 2)


def metric(value: Decimal, unit: MetricUnit) -> str:
    if unit is MetricUnit.RATIO:
        return f"{_fixed(value * 100, 2)}%"
    if unit is MetricUnit.TIMES:
        return f"{_fixed(value, 2)}x"
    return f"PKR {_fixed(value / MILLION, 1)}m"


def _rate(value: Decimal) -> str:
    return metric(value, MetricUnit.RATIO)


def _pkr(value: Decimal) -> str:
    return f"PKR {_fixed(value, 2)}"


def _money(value: Decimal, unit: FactUnit) -> str:
    """A model input or present value: amounts in PKR millions, per-share values in rupees."""
    if unit is FactUnit.MONETARY:
        return f"PKR {amount(value, unit)}m"
    if unit is FactUnit.MONETARY_PER_SHARE:
        return _pkr(value)
    return amount(value, unit)


class _Index:
    """Records each figure the sheet writes, with what it measures."""

    def __init__(self, brief: CompanyBriefRead) -> None:
        self.figures: list[SheetFigure] = []
        self._symbol = brief.company.symbol
        self._year_end_month = brief.company.fiscal_year_end_month

    def figure(
        self,
        written: str,
        unit: SheetUnit,
        label: str,
        subjects: Iterable[str] = (),
        *,
        period: str | None = None,
        entity: str | None = None,
        model: Model | None = None,
        scenario: Scenario | None = None,
        direction: Direction | None = None,
        sensitivity: bool = False,
        dcf_base: BaseMethod | None = None,
        alternative: bool = False,
    ) -> str:
        """Index ``written`` and return it, for the sheet's text."""
        number = _WRITTEN_NUMBER.search(written)
        if number is None:
            raise ValueError(f"no number in {written!r}")
        self.figures.append(
            SheetFigure(
                written=written,
                value=Decimal(number[0].replace(",", "")),
                unit=unit,
                label=label,
                subjects=frozenset(subjects),
                period=period,
                periods=(
                    figure_period_tokens(period, self._year_end_month) if period else frozenset()
                ),
                entity=entity or self._symbol,
                model=model,
                scenario=scenario,
                direction=direction,
                sensitivity=sensitivity,
                dcf_base=dcf_base,
                alternative=alternative,
            )
        )
        return written


def _cell(index: _Index, line: BriefLine, column: str, value: BriefValue) -> str:
    written = index.figure(
        amount(value.value, value.unit),
        _FACT_UNITS.get(value.unit, SheetUnit.NUMBER),
        line.label,
        statement_subjects(line.key),
        period=column,
    )
    mark = f" {THIRD_PARTY}" if value.basis is ValueBasis.THIRD_PARTY else ""
    return f"{column} {written}{mark}"


def _line(index: _Index, line: BriefLine, columns: list[tuple[int, str]]) -> str | None:
    if line.emphasis is Emphasis.ITEM and line.key not in KEY_ITEMS:
        return None
    cells = [
        _cell(index, line, label, value)
        for position, label in columns
        if position < len(line.values) and (value := line.values[position]) is not None
    ]
    return f"{line.label}: {'; '.join(cells)}" if cells else None


def _statement(
    index: _Index, statement: BriefStatement, shown: frozenset[str] = frozenset()
) -> list[str]:
    """The statement's most recent columns, leaving out those already ``shown``."""
    count = COLUMNS.get((statement.statement, statement.frequency), 2)
    columns = [
        (position, column.label)
        for position, column in enumerate(statement.columns)
        if column.label not in shown
    ][:count]
    lines = [text for line in statement.lines if (text := _line(index, line, columns))]
    if not lines:
        return []
    return [f"{statement.title}, {statement.frequency.value} (PKR m unless stated)", *lines]


def _metric(index: _Index, item: BriefMetric) -> str:
    written = index.figure(
        metric(item.value, item.unit),
        _METRIC_UNITS[item.unit],
        item.name,
        metric_subjects(item.key),
        period=item.period_label,
    )
    mark = f" {PROVISIONAL}" if item.provisional else ""
    return f"- {item.name} ({item.period_label}): {written}{mark}"


def _metrics(index: _Index, items: list[BriefMetric]) -> list[str]:
    """Each metric's latest value; those last calculable long before the newest apart."""
    if not items:
        return []
    newest = max(item.period_end for item in items)
    recent = [item for item in items if newest - item.period_end <= STALE_AFTER]
    older = [item for item in items if newest - item.period_end > STALE_AFTER]
    lines = ["", "Latest metrics", *(_metric(index, item) for item in recent)]
    if older:
        lines += [
            "",
            "Metrics with no value for a recent period (the last one shown; do not present "
            "them as current)",
            *(_metric(index, item) for item in older),
        ]
    return lines


def _dividends(index: _Index, analysis: DividendAnalysisRead) -> list[str]:
    lines = ["Dividends per fiscal year (third-party dividend records)"]
    for year in analysis.years:
        if year.dividend_per_share is None:
            lines.append(f"- {year.fiscal_year}: not matched to the source's total")
            continue
        label = year.fiscal_year
        dps = index.figure(
            _pkr(year.dividend_per_share),
            SheetUnit.PKR,
            "Dividend per share",
            {"dividend_per_share"},
            period=label,
        )
        parts = [f"{dps} per share"]
        if year.payout_ratio is not None:
            payout = index.figure(
                _rate(year.payout_ratio), SheetUnit.PERCENT, "Payout", {"payout"}, period=label
            )
            parts.append(f"payout {payout}")
        if year.dividend_cover is not None:
            cover = index.figure(
                metric(year.dividend_cover, MetricUnit.TIMES),
                SheetUnit.TIMES,
                "Dividend cover",
                {"dividend_cover"},
                period=label,
            )
            parts.append(f"cover {cover}")
        state = " (year not complete)" if year.attribution is Attribution.UNCONFIRMED else ""
        lines.append(f"- {label}{state}: {', '.join(parts)}")
    summary = analysis.summary
    if summary.dividend_yield is not None:
        latest = summary.latest_fiscal_year
        dividend_yield = index.figure(
            _rate(summary.dividend_yield),
            SheetUnit.PERCENT,
            f"Yield on {latest}'s dividends",
            {"dividend_yield"},
            period=latest,
        )
        lines.append(f"- Yield on {latest}'s dividends: {dividend_yield}")
    lines.append(
        f"- Paid in {summary.years_paid} of {summary.years_covered} fiscal years; "
        f"{summary.consecutive_years} consecutive; {summary.cuts} cut(s)"
    )
    if summary.growth_rate is not None:
        growth = index.figure(
            _rate(summary.growth_rate),
            SheetUnit.PERCENT,
            "Dividend growth a year",
            period=f"{summary.growth_from} to {summary.growth_to}",
        )
        lines.append(
            f"- Dividend growth: {growth} a year from {summary.growth_from} to {summary.growth_to}"
        )
    return lines


def _valued(
    index: _Index,
    item: BriefValuationItem,
    *,
    entity: str | None = None,
    year: str | None = None,
    reasons: bool = True,
) -> str:
    """A multiple as "name, period: value". At a past fiscal ``year`` end the line names the
    year, so the period is left out of the text (the index still has it)."""
    name = item.name if year or not item.period_label else f"{item.name}, {item.period_label}"
    if item.status is not MetricStatus.COMPUTED or item.value is None:
        if not reasons:
            return f"{name}: not available"
        why = plain_reason(item.reason) if item.reason else item.status.value
        return f"{name}: not available ({why})"
    written = index.figure(
        metric(item.value, item.unit),
        _METRIC_UNITS[item.unit],
        item.name,
        VALUATION_SUBJECTS.get(item.key, ()),
        period=year or item.period_label,
        entity=entity,
    )
    mark = f" {PROVISIONAL}" if item.provisional else ""
    return f"{name}: {written}{mark}"


def _scenarios(
    assumptions: ModelAssumptions,
) -> list[tuple[Scenario, ScenarioAssumptionsInput]]:
    """Bear, base, bull: the cases the run has, in that order."""
    entered = assumptions.scenarios
    cases = (
        (Scenario.BEAR, entered.bear),
        (Scenario.BASE, entered.base),
        (Scenario.BULL, entered.bull),
    )
    return [(scenario, a) for scenario, a in cases if a is not None]


def _assumptions(index: _Index, assumptions: ModelRunAssumptionsRead) -> list[str]:
    def rate(value: Decimal, label: str, subjects: set[str], scenario: Scenario) -> str:
        return index.figure(_rate(value), SheetUnit.PERCENT, label, subjects, scenario=scenario)

    years = assumptions.forecast_years
    lines = [f"Assumptions used by the run ({years} forecast years; rates a year)"]
    for scenario, a in _scenarios(assumptions):
        cost = rate(a.cost_of_equity, "Cost of equity", {"cost_of_equity"}, scenario)
        growth = rate(a.growth_rate, "Growth over the forecast years", {"growth_rate"}, scenario)
        terminal = rate(a.terminal_growth_rate, "Terminal growth", {"terminal_growth"}, scenario)
        payout = rate(a.payout_ratio, "Payout ratio", {"payout", "ddm"}, scenario)
        lines.append(
            f"- {scenario.value.capitalize()} case: cost of equity {cost}; growth {growth} for "
            f"{years} years, then terminal growth {terminal}; payout {payout} (dividend "
            "discount only)"
        )
    if assumptions.defaults_version is not None:
        lines.append(f"- The rates are Finura's market defaults {assumptions.defaults_version}.")
    if (source := _payout_source(assumptions)) is not None:
        lines.append(f"- {source}")
    return lines


def _payout_source(assumptions: ModelRunAssumptionsRead) -> str | None:
    """Where the payout ratio came from, in words; ``None`` when the run did not record it."""
    found = assumptions.payout_provenance
    if isinstance(found, EnteredPayoutRead):
        return "Payout ratio: entered by the owner."
    if not isinstance(found, PayoutProvenanceRead):
        return None
    every = len(found.scenarios) == len(_scenarios(assumptions))
    cases = "" if every else f" ({', '.join(s.value for s in found.scenarios)} case only)"
    verified = [y.fiscal_year for y in found.years if not y.eps_third_party_sources]
    third_party = [y.fiscal_year for y in found.years if y.eps_third_party_sources]
    eps = "; ".join(
        part
        for part in (
            f"verified EPS for {', '.join(verified)}" if verified else "",
            f"third-party EPS for {', '.join(third_party)}" if third_party else "",
        )
        if part
    )
    capped = ", capped at 100%" if found.capped else ""
    provisional = (
        f", so the dividend discount is provisional {PROVISIONAL}" if found.third_party else ""
    )
    return (
        f"Payout ratio{cases}: the average of the {', '.join(y.fiscal_year for y in found.years)} "
        f"payout ratios{capped} (market defaults {found.defaults_version}), from third-party "
        f"dividends ({found.dividend_source}, matched to {found.distribution_source}'s yearly "
        f"totals) and {eps}{provisional}."
    )


def _input(index: _Index, model: Model, used: BriefModelInput) -> str:
    label = _LABELS.get(used.concept, used.concept.replace("_", " "))
    written = index.figure(
        _money(used.value, used.unit),
        _FACT_UNITS.get(used.unit, SheetUnit.NUMBER),
        label[0].upper() + label[1:],
        {*statement_subjects(used.concept), MODEL_SUBJECTS[model]},
        period=used.period_label,
        model=model,
    )
    mark = f" {THIRD_PARTY}" if used.third_party_sources else ""
    return f"{label} {used.period_label}: {written}{mark}"


def _model_value(index: _Index, item: BriefModelValue, *, show_base: bool) -> str:
    """One case's value, against the run's price, with its present values. The dividend
    discount's base dividend is shown here when the cases do not share one."""
    case = f"{item.scenario.value.capitalize()} case"
    if item.value_per_share is None:
        why = plain_reason(item.reason) if item.reason else item.status.value
        return f"{case}: not available ({why})"
    model = MODEL_SUBJECTS[item.model]

    def figure(
        written: str,
        unit: SheetUnit,
        label: str,
        subjects: set[str],
        direction: Direction | None = None,
    ) -> str:
        return index.figure(
            written,
            unit,
            label,
            subjects,
            period=item.period_label,
            model=item.model,
            scenario=item.scenario,
            direction=direction,
            dcf_base=item.base_method,
            alternative=not item.primary,
        )

    value = figure(
        _pkr(item.value_per_share),
        SheetUnit.PKR,
        f"{item.name} value per share",
        {"intrinsic", model},
    )
    parts = [f"{value} per share"]
    if item.difference_to_price is not None:
        direction = Direction.ABOVE if item.difference_to_price >= 0 else Direction.BELOW
        gap = figure(
            _rate(abs(item.difference_to_price)),
            SheetUnit.PERCENT,
            f"{item.name} against the run's price ({direction.value})",
            {"intrinsic", model, "price_gap"},
            direction,
        )
        parts.append(f"{gap} {direction.value} the run's price")
    if (breakdown := item.breakdown) is not None:
        per_share = item.model is Model.DDM
        unit = FactUnit.MONETARY_PER_SHARE if per_share else FactUnit.MONETARY
        sheet_unit = SheetUnit.PKR if per_share else SheetUnit.PKR_MILLIONS
        if per_share and show_base:
            base = figure(
                _pkr(breakdown.base),
                SheetUnit.PKR,
                "Base dividend (EPS x payout)",
                {model, "dividend_per_share"},
            )
            parts.append(f"base dividend (EPS x payout) {base}")
        forecast = figure(
            _money(breakdown.present_value_forecast, unit),
            sheet_unit,
            f"{item.name}: present value of the forecast years",
            {model, "present_value"},
        )
        terminal = figure(
            _money(breakdown.present_value_terminal, unit),
            sheet_unit,
            f"{item.name}: present value of the terminal value",
            {model, "present_value", "terminal_value"},
        )
        total = breakdown.present_value_forecast + breakdown.present_value_terminal
        text = f"present value of the forecast years {forecast}, of the terminal value {terminal}"
        if total > 0:
            share = figure(
                _rate(breakdown.present_value_terminal / total),
                SheetUnit.PERCENT,
                f"{item.name}: terminal value's share of the total",
                {model, "terminal_value"},
            )
            text += f" (terminal value {share} of the total)"
        parts.append(text + (" per share" if per_share else ""))
    mark = f" {PROVISIONAL}" if item.provisional else ""
    return f"{case}: {'; '.join(parts)}{mark}"


def _sensitivity(
    index: _Index, table: SensitivityRead, assumptions: ModelAssumptions
) -> str | None:
    """The base case's value as the cost of equity moves (at its terminal growth) and as
    terminal growth moves (at its cost of equity), and the range of every cell."""
    model = table.model
    subjects = {"intrinsic", MODEL_SUBJECTS[model], "sensitivity"}
    cells = [v for row in table.values for v in row if v is not None]
    if not cells:
        return None

    def cell(value: Decimal, label: str) -> str:
        return index.figure(
            _fixed(value, 2),
            SheetUnit.PKR,
            f"{MODEL_NAMES[model]} sensitivity, {label}",
            subjects,
            model=model,
            sensitivity=True,
        )

    def axis(value: Decimal, label: str, subject: str) -> str:
        return index.figure(_rate(value), SheetUnit.PERCENT, label, {subject})

    pieces: list[str] = []
    base = assumptions.scenarios.base
    if base.cost_of_equity in table.cost_of_equity and base.terminal_growth_rate in (
        table.terminal_growth_rate
    ):
        row = table.cost_of_equity.index(base.cost_of_equity)
        column = table.terminal_growth_rate.index(base.terminal_growth_rate)
        by_rate = [
            (rate, value)
            for rate, values in zip(table.cost_of_equity, table.values, strict=True)
            if (value := values[column]) is not None
        ]
        by_growth = [
            (growth, value)
            for growth, value in zip(table.terminal_growth_rate, table.values[row], strict=True)
            if value is not None
        ]
        for points, name, subject, held in (
            (
                by_rate,
                "cost of equity",
                "cost_of_equity",
                f"terminal growth {_rate(base.terminal_growth_rate)}",
            ),
            (
                by_growth,
                "terminal growth",
                "terminal_growth",
                f"cost of equity {_rate(base.cost_of_equity)}",
            ),
        ):
            if len(points) <= 1:
                continue
            ends = [points[0], points[-1]]
            said = [
                f"{axis(at, f'Sensitivity table {name}', subject)} gives "
                f"{cell(value, f'{name} {_rate(at)}, {held}')}"
                for at, value in ends
            ]
            pieces.append(f"{name} {' and '.join(said)} ({held})")
    lowest = cell(min(cells), "lowest cell")
    highest = cell(max(cells), "highest cell")
    pieces.append(f"every cell {lowest} to {highest}")
    return (
        f"- Sensitivity of the base case, PKR per share ({SENSITIVITY_NOTE}): {'; '.join(pieces)}"
    )


def _model(
    index: _Index,
    model: Model,
    items: list[BriefModelValue],
    table: SensitivityRead | None,
    assumptions: ModelAssumptions,
    *,
    stale: list[ModelStalenessRead],
) -> list[str]:
    # Reasons affecting every model are given once, on the run.
    own = [s.message for s in stale if s.models == [model]]
    out_of_date = f" (out of date: {'; '.join(own)})" if own else ""
    lines = [f"{MODEL_NAMES[model]}{out_of_date}. {MODEL_METHODS[model]}"]
    if model is Model.DCF and (chosen := items[0].fcf_base) is not None:
        lines.append(f"- Base: {chosen.name.lower()}, {chosen.label}. {chosen.selection}.")
    computed = [item for item in items if item.value_per_share is not None]
    if computed:
        first = computed[0]
        lines.append(f"- Inputs: {'; '.join(_input(index, model, used) for used in first.inputs)}")
        if model is Model.DCF and first.breakdown is not None:
            base = index.figure(
                _money(first.breakdown.base, FactUnit.MONETARY),
                SheetUnit.PKR_MILLIONS,
                "Free cash flow the discounted cash flow grows",
                {"dcf", "free_cash_flow"},
                period=first.period_label,
                model=model,
                dcf_base=first.base_method,
            )
            mark = f" {PROVISIONAL}" if first.provisional else ""
            lines.append(f"- Base: free cash flow {first.period_label}: {base}{mark}")
    dividends = {item.breakdown.base for item in computed if item.breakdown is not None}
    shared_dividend = model is Model.DDM and len(dividends) == 1
    if shared_dividend:
        first = computed[0]
        base = index.figure(
            _pkr(dividends.pop()),
            SheetUnit.PKR,
            "Base dividend (EPS x payout)",
            {"ddm", "dividend_per_share"},
            period=first.period_label,
            model=model,
        )
        mark = f" {PROVISIONAL}" if first.provisional else ""
        lines.append(f"- Base: dividend of EPS x payout, every case: {base}{mark}")
    lines += [f"- {_model_value(index, item, show_base=not shared_dividend)}" for item in items]
    if computed and table is not None and (sensitivity := _sensitivity(index, table, assumptions)):
        lines.append(sensitivity)
    return lines


def _cash_flow_checks(items: list[BriefModelValue]) -> list[str]:
    """The checks on the free cash flow bases' years, once each (every base shares them)."""
    bases = [item.fcf_base for item in items if item.fcf_base is not None]
    if not bases:
        return []
    flags = dict.fromkeys(
        (f.severity, plain_reason(f.message)) for base in bases for f in base.flags
    )
    if not flags:
        return [
            f"- Free cash flow checks ({bases[0].checks_version}): no unusual year or possible "
            "structural break in the years checked."
        ]
    lines = [
        f"- Free cash flow checks (Finura's fixed rules, {bases[0].checks_version}; flags to "
        "read with the bases, not corrections):"
    ]
    lines += [
        f"  - {'[no average spans this] ' if severity is Severity.BLOCKING else ''}{message}"
        for severity, message in flags
    ]
    return lines


def _alternative_bases(index: _Index, items: list[BriefModelValue]) -> list[str]:
    """The discounted cash flow on its other free cash flow bases: for comparison only."""
    alternatives = [item for item in items if not item.primary and item.fcf_base is not None]
    if not alternatives:
        return []
    policy = alternatives[0].fcf_base.policy_version if alternatives[0].fcf_base else ""
    lines = [
        "- Other free cash flow bases, for comparison only (not the discounted cash flow's "
        f"value; Finura's policy {policy} keeps the base above). Present them as alternatives, "
        "all of them, never one alone as the value:"
    ]
    for method in dict.fromkeys(item.base_method for item in alternatives):
        cases = [item for item in alternatives if item.base_method is method]
        base = cases[0].fcf_base
        if base is None or method is None:
            continue
        parts: list[str] = []
        if base.amount is not None:
            amount = index.figure(
                _money(base.amount, FactUnit.MONETARY),
                SheetUnit.PKR_MILLIONS,
                f"{base.name} free cash flow",
                {"dcf", "free_cash_flow"},
                period=base.label,
                model=Model.DCF,
                dcf_base=method,
                alternative=True,
            )
            parts.append(f"free cash flow {amount}")
        valued = [item for item in cases if item.value_per_share is not None]
        if valued:
            values = ", ".join(
                f"{item.scenario.value} "
                + index.figure(
                    _pkr(item.value_per_share),
                    SheetUnit.PKR,
                    f"Discounted cash flow value per share on the {base.name.lower()} base",
                    {"intrinsic", "dcf"},
                    period=base.label,
                    model=Model.DCF,
                    scenario=item.scenario,
                    dcf_base=method,
                    alternative=True,
                )
                for item in valued
                if item.value_per_share is not None
            )
            parts.append(f"{values} per share")
        else:
            why = cases[0].reason or base.reason
            parts.append(f"not available ({plain_reason(why) if why else 'blocked'})")
        mark = f" {PROVISIONAL}" if base.provisional and valued else ""
        lines.append(f"  - {base.name}, {base.label}: {'; '.join(parts)}{mark}")
    return lines


def _models(index: _Index, brief: CompanyBriefRead) -> list[str]:
    models = brief.valuation_models
    if models is None:
        return [NO_INTRINSIC_VALUE]
    price = index.figure(
        _pkr(models.price),
        SheetUnit.PKR,
        "Share price the intrinsic-value run compares with",
        {"share_price"},
        period=models.price_date.isoformat(),
    )
    every = [s.message for s in models.stale_reasons if len(s.models) > 1]
    stale = f" (out of date: {'; '.join(every)})" if every else ""
    lines = [
        f"Intrinsic value per share, calculated by Finura at the close of {models.price_date} "
        f"({price}){stale}. These are estimates that depend on the assumptions below, not fair "
        "values or price targets."
    ]
    if brief.price is not None and brief.price.trade_date != models.price_date:
        lines.append(
            f"The run's price is not the latest close (that is {brief.price.trade_date}); its "
            "comparisons with the price are with the run's price."
        )
    lines += _assumptions(index, models.assumptions)
    if models.note:
        lines.append(
            "Note stored with the run (free text; the assumptions above are the ones used): "
            f"{models.note}"
        )
    for model in Model:
        rows = [item for item in models.items if item.model is model]
        items = [item for item in rows if item.primary]
        if not items:
            continue
        chosen = items[0].base_method
        table = next(
            (t for t in models.sensitivities if t.model is model and t.base_method == chosen),
            None,
        )
        lines += _model(index, model, items, table, models.assumptions, stale=models.stale_reasons)
        if model is Model.DCF:
            lines += _cash_flow_checks(rows)
            lines += _alternative_bases(index, rows)
    return lines


def _valuation(index: _Index, brief: CompanyBriefRead) -> list[str]:
    lines: list[str] = []
    if (valuation := brief.valuation) is not None:
        stale = "" if valuation.latest_is_current else STALE_RUN
        lines.append(f"Valuation multiples at the close of {valuation.price_date}{stale}")
        lines += [f"- {_valued(index, item)}" for item in valuation.items]
    return lines + _models(index, brief)


def _history(index: _Index, brief: CompanyBriefRead) -> list[str]:
    if not brief.valuation_history:
        return []
    lines = [f"{brief.company.symbol}'s own valuation at past fiscal year ends"]
    for year in brief.valuation_history:
        close = index.figure(
            _pkr(year.price), SheetUnit.PKR, "Share price", {"share_price"}, period=year.fiscal_year
        )
        items = "; ".join(
            _valued(index, item, year=year.fiscal_year, reasons=False) for item in year.items
        )
        lines.append(f"- {year.fiscal_year} (close of {year.price_date}, {close}): {items}")
    return lines


def _peers(index: _Index, brief: CompanyBriefRead) -> list[str]:
    if not brief.peers:
        return []
    lines = [f"Sector peers ({brief.company.sector_name}), latest valuation runs"]
    for peer in brief.peers:
        if peer.valuation is None:
            lines.append(f"- {peer.symbol}: no valuation run")
            continue
        items = "; ".join(
            _valued(index, item, entity=peer.symbol, reasons=False)
            for item in peer.valuation.items
            if item.key in PEER_KEYS
        )
        stale = "" if peer.valuation.latest_is_current else ", run out of date"
        lines.append(
            f"- {peer.symbol} ({peer.statement_scope.value}, close of "
            f"{peer.valuation.price_date}{stale}): {items}"
        )
    return lines


def _computed(item: BriefValuationItem | None) -> Decimal | None:
    if item is None or item.status is not MetricStatus.COMPUTED:
        return None
    return item.value


def _rank(position: int, count: int) -> str:
    if position == 1:
        return f"the lowest of {count}"
    if position == count:
        return f"the highest of {count}"
    suffix = {2: "nd", 3: "rd"}.get(position, "th")
    return f"the {position}{suffix} lowest of {count}"


def _comparison(brief: CompanyBriefRead, compared: Compared) -> str | None:
    current_key, history_key, label = compared
    items = {item.key: item for item in brief.valuation.items} if brief.valuation else {}
    current = items.get(current_key)
    now = _computed(current)
    if current is None or now is None:
        return None
    parts = [f"{label}: {metric(now, current.unit)} now"]
    history = [
        (year.fiscal_year, value)
        for year in brief.valuation_history
        for item in year.items
        if item.key == history_key and (value := _computed(item)) is not None
    ]
    if history:
        values = [value for _, value in history]
        below = sum(value < now for value in values)
        first, last = history[-1][0], history[0][0]
        years = first if first == last else f"{first} to {last}"
        low, high = metric(min(values), current.unit), metric(max(values), current.unit)
        span = low if low == high else f"{low} to {high}"
        parts.append(
            f"own past fiscal year ends ({years}) {span}, now above {below} of those {len(values)}"
        )
    peers = [
        (peer.symbol, peer.statement_scope, value)
        for peer in brief.peers
        if peer.valuation is not None
        for item in peer.valuation.items
        if item.key == current_key and (value := _computed(item)) is not None
    ]
    if peers:
        everyone = sorted([*(value for _, _, value in peers), now])
        scopes = ", ".join(
            f"{symbol} {scope.value}"
            for symbol, scope in [
                (brief.company.symbol, brief.statement_scope),
                *((symbol, scope) for symbol, scope, _ in peers),
            ]
        )
        rank = _rank(everyone.index(now) + 1, len(everyone))
        parts.append(f"{rank} with its sector peers ({scopes})")
    return "- " + "; ".join(parts)


def _comparisons(brief: CompanyBriefRead) -> list[str]:
    lines = [line for compared in COMPARED if (line := _comparison(brief, compared))]
    if not lines:
        return []
    return [
        "Comparison worked out by Finura (provisional where the figures above are; peers may "
        "report other statements, as named)",
        *lines,
    ]


def grounded_fact_sheet(brief: CompanyBriefRead) -> FactSheet:
    """The fact sheet and the index of every figure in it."""
    index = _Index(brief)
    company = brief.company
    lines = [
        f"{company.symbol}: {company.name}. Sector: {company.sector_name}. "
        f"Fiscal year ends in month {company.fiscal_year_end_month}. "
        f"Statements: {brief.statement_scope.value}. Currency: {brief.currency}.",
        f"{THIRD_PARTY} = a third-party (vendor) figure, not verified from the company's reports. "
        f"{PROVISIONAL} = calculated with third-party figures.",
        PERIOD_LABELS,
    ]
    if brief.coverage.latest_period_end is not None:
        lines.append(f"Latest verified figures: to {brief.coverage.latest_period_end}.")
    lines.append("")
    if brief.price is not None:
        price = index.figure(
            _pkr(brief.price.price),
            SheetUnit.PKR,
            "Share price",
            {"share_price"},
            period=brief.price.trade_date.isoformat(),
        )
        lines.append(f"Share price: {price} (close of {brief.price.trade_date})")
    else:
        lines.append("Share price: none stored")
    sections = (
        _valuation(index, brief),
        _peers(index, brief),
        _history(index, brief),
        _comparisons(brief),
    )
    for section in sections:
        if section:
            lines += ["", *section]
    if brief.metrics is not None:
        lines += _metrics(index, brief.metrics.items)
    annual = {
        statement.statement: frozenset(column.label for column in statement.columns)
        for statement in brief.statements
        if statement.frequency is Frequency.ANNUAL
    }
    for statement in brief.statements:
        # A cumulative quarterly view repeats the fiscal year; the annual view shows it.
        shown = annual.get(statement.statement, frozenset())
        if statement.frequency is Frequency.ANNUAL:
            shown = frozenset()
        if rendered := _statement(index, statement, shown):
            lines += ["", *rendered]
    if brief.dividend_analysis is not None:
        lines += ["", *_dividends(index, brief.dividend_analysis)]
    if brief.caveats:
        lines += ["", "Caveats", *(f"- {caveat.message}" for caveat in brief.caveats)]
    return FactSheet(
        text="\n".join(lines),
        figures=tuple(index.figures),
        entities=(company.symbol, *(peer.symbol for peer in brief.peers)),
    )


def fact_sheet(brief: CompanyBriefRead) -> str:
    return grounded_fact_sheet(brief).text
