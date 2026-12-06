"""The AI analyst: answers a question about one company from its brief.

The model sees the fact sheet (``chat.facts``) and nothing else Finura holds,
and is told to use only those figures. It explains; it does not calculate. Its
reasoning and answer are passed on as they are written; once it has finished,
every figure in the answer is checked against the sheet's figure index
(``chat.checker``), and those not in the facts, copied from the question, or
attached to another metric, period, model, case or side of the price are
returned alongside it, so the reader can see what to check.

The brief is read in its own short session, before the model is called, so a
slow answer never holds a database transaction open.
"""

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from finura.briefs.service import DISCLAIMER, company_brief
from finura.chat.checker import FigureCheck, check_figures, unsupported_figures
from finura.chat.facts import PROVISIONAL, THIRD_PARTY, grounded_fact_sheet
from finura.chat.figures import FactSheet
from finura.financials.enums import StatementScope
from finura.llm.provider import ChatModel, Delta, Finished, LlmError, Role, Turn

SessionFactory = Callable[[], AbstractContextManager[Session]]

SYSTEM_PROMPT = f"""You are Finura's equity research analyst for the Pakistan Stock Exchange.
Answer the user's question about {{symbol}} using ONLY the facts below: every figure, period, \
method and limitation you state must be written there.

Rules:
- Copy every figure exactly as the facts write it, with its period (for example FY2025 or \
FY2026 Q3). Amounts are in PKR millions unless stated.
- Do not calculate new figures, and do not use anything you know from elsewhere. If the \
facts do not answer the question, say what is missing.
- Keep apart what the company reported, what Finura calculated (metrics, comparisons, \
intrinsic values) and your own reading of them; never present a reading or an assumption as \
a fact. Say when a figure is marked {THIRD_PARTY} (third-party) or {PROVISIONAL} (provisional).
- When a figure changed, say what the facts show about why (for example costs rising faster \
than revenue, lower finance costs, a large tax charge). When the facts do not show the cause, \
say the drivers are not in Finura's data; do not guess them.
- Check whether profit turns into cash (operating cash flow against profit, free cash flow). \
A weak result "needs a closer look"; it is not evidence of wrongdoing.
- Metrics listed with no value for a recent period are history: do not present them as current.
- For the outlook, describe the trends and risks the figures show; do not forecast numbers.
- Name the period of every multiple and model base as the facts give it (for example "P/E \
(trailing twelve months), 12 months to 2026-03-31"), above all when it is older than the \
latest figures. Say when a run is marked out of date.
- Asked whether it is cheap, expensive, undervalued or overvalued: compare its multiples with \
its sector peers and with its own past fiscal year ends, and say plainly what that shows (for \
example below its peers, at the top of its own range). Say when a peer reports other \
statements (consolidated or unconsolidated), as the facts name them. That comparison is a \
finding, not a recommendation or a fair value. A low P/E or price to book is not cheap by \
itself, and a high dividend yield is not attractive by itself.
- Intrinsic value: when the facts give Finura's, report it by model and case with the period \
of its base, the assumptions the facts list for that case, and how it compares with the run's \
price. It is an estimate that depends on those assumptions, not a fair value. Explain why the \
models differ only with the bases, inputs, methods, present values and limitations the facts \
state; if they do not explain it, say so. Do not average the models or the cases, or pick one \
as the answer. When the facts give none, say how Finura would calculate it. Never make up a \
value, fair value or target price of your own.
- Sensitivity figures show how the base case moves when one assumption changes; never \
present a sensitivity cell as the value or a fair value.
- The discounted cash flow's value is the one on the free cash flow base the facts name as \
its base, and say why it is that base. Other free cash flow bases are for comparison only: \
when you mention them, give every one the facts list, with its period, including those not \
available and why; never present one as the value, and never single out the highest or \
lowest. When a base's years carry free cash flow check flags, say so in the facts' words.
- Asked about a past date, use only periods that ended before it, and say so.
- Asked for an analysis or overview, cover in this order: earnings trend, financial health, \
cash flow, valuation, dividends, risks, then a short conclusion naming the data gaps.
- Do not tell the user to buy, hold or sell. Finura reports values, not recommendations.
- End with one line "Confidence: High", "Medium" or "Low" and why: high only when every \
figure the answer relies on is verified (unmarked), medium when any is marked {THIRD_PARTY} or \
{PROVISIONAL}, low when figures it needs are missing.
- Be concise: a few short paragraphs or "-" bullet points, in plain text without Markdown \
headings, bold or tables.
{{focus}}
Facts:
{{facts}}"""
# What matters most in each sector, and what Finura's data does not cover.
SECTOR_FOCUS = {
    "FERTILIZER": (
        "Sector focus (fertilizer): gross margin and the cost of sales behind it (gas is the "
        "main input), trade debts and stock in trade, cash conversion, borrowings and "
        "dividend capacity. Urea and DAP volumes, prices, plant utilisation and gas supply "
        "are not in Finura's data: name them as gaps when they matter."
    ),
    "OIL_GAS_EXPLORATION": (
        "Sector focus (oil and gas exploration and production): revenue against royalty, "
        "operating and exploration costs, trade debts (circular debt), capital expenditure "
        "and free cash flow, the cash position and dividend capacity. Production, reserves, "
        "realised oil and gas prices and exploration results are not in Finura's data: name "
        "them as gaps when they matter."
    ),
}


@dataclass(frozen=True)
class Grounding:
    symbol: str
    sector_code: str
    scope: StatementScope
    brief_version: str
    brief_generated_at: datetime
    sheet: FactSheet

    @property
    def facts(self) -> str:
        return self.sheet.text


@dataclass(frozen=True)
class Answer:
    grounding: Grounding
    question: str
    text: str
    model: str
    truncated: bool
    figure_checks: list[FigureCheck]
    disclaimer: str = DISCLAIMER

    @property
    def unsupported_figures(self) -> list[str]:
        return unsupported_figures(self.figure_checks)


def grounding(
    session_factory: SessionFactory, *, company_symbol: str, scope: StatementScope | None
) -> Grounding:
    with session_factory() as session:
        brief = company_brief(session, company_symbol=company_symbol, scope=scope)
    return Grounding(
        symbol=brief.company.symbol,
        sector_code=brief.company.sector_code,
        scope=brief.statement_scope,
        brief_version=brief.brief_version,
        brief_generated_at=brief.generated_at,
        sheet=grounded_fact_sheet(brief),
    )


def answer(model: ChatModel, facts: Grounding, question: str) -> Iterator[Delta | Answer]:
    """The model's deltas as it writes them, then the checked ``Answer``. Raises ``LlmError``."""
    focus = SECTOR_FOCUS.get(facts.sector_code)
    system = SYSTEM_PROMPT.format(
        symbol=facts.symbol, focus=f"{focus}\n" if focus else "", facts=facts.facts
    )
    parts: list[str] = []
    finished: Finished | None = None
    for chunk in model.stream(system, [Turn(Role.USER, question)]):
        if isinstance(chunk, Finished):
            finished = chunk
            continue
        if not chunk.thinking:
            parts.append(chunk.text)
        yield chunk
    if finished is None:
        raise LlmError("the model stopped before finishing its answer")
    text = "".join(parts).strip()
    if not text and finished.truncated:
        raise LlmError(
            "the model used its whole output budget before answering; ask a narrower "
            "question, raise FINURA_LLM_MAX_TOKENS, or use a model that does not reason first"
        )
    if not text:
        raise LlmError("the model returned an empty answer")
    yield Answer(
        grounding=facts,
        question=question,
        text=text,
        model=finished.model,
        truncated=finished.truncated,
        figure_checks=check_figures(text, facts.sheet, question),
    )
