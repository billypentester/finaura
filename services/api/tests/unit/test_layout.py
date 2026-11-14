"""Table reconstruction from positioned words, using layouts seen in real PSX filings.

Word positions mimic real statements; the labels and numbers are synthetic.
"""

from finura.extraction.layout import group_lines, parse_statement_tables
from finura.extraction.types import Word
from finura.financials.enums import StatementType


def _line(top: float, *tokens: tuple[str, float, float]) -> list[Word]:
    return [Word(text, x0, x1, top, top + 8) for text, x0, x1 in tokens]


def test_touching_fragments_are_one_token() -> None:
    # A leading digit and an opening parenthesis drawn as separate text objects.
    (line,) = group_lines(
        _line(
            100,
            ("Revenue", 57, 103),
            ("9", 394, 400),
            ("5,293,909", 400, 451),
            ("(", 489, 493),
            ("40,988,198)", 493, 554),
        )
    )
    assert [w.text for w in line.words] == ["Revenue", "95,293,909", "(40,988,198)"]


def test_spaced_words_are_not_merged() -> None:
    (line,) = group_lines(_line(100, ("Cost", 57, 80), ("of", 83, 93), ("sales", 96, 123)))
    assert [w.text for w in line.words] == ["Cost", "of", "sales"]


def _two_panel_balance_sheet() -> list[Word]:
    words = _line(
        40,
        ("STATEMENT", 57, 140),
        ("OF", 143, 155),
        ("FINANCIAL", 158, 220),
        ("POSITION", 223, 280),
    )
    words += _line(
        60,
        ("March", 230, 260),
        ("31,", 262, 278),
        ("December", 295, 340),
        ("31,", 342, 358),
        ("March", 610, 640),
        ("31,", 642, 658),
        ("December", 675, 720),
        ("31,", 722, 738),
    )
    words += _line(
        70, ("2026", 255, 278), ("2025", 335, 358), ("2026", 635, 658), ("2025", 715, 738)
    )
    words += _line(80, ("(Rupees", 280, 320), ("'000)", 322, 350))
    rows = [
        ("Share", "capital", "1,000", "900", "Intangible", "assets", "50", "40"),
        ("Revenue", "reserves", None, None, "Long", "investments", "300", "250"),
        ("General", "reserves", "2,000", "1,800", "Stock", "trade", "75", "60"),
    ]
    for index, (l1, l2, a, b, r1, r2, c, d) in enumerate(rows):
        top = 100 + index * 12
        tokens = [(l1, 57, 90), (l2, 93, 130)]
        tokens += [(a, 250, 278), (b, 330, 358)] if a and b else []
        tokens += [(r1, 400, 440), (r2, 443, 490), (c, 640, 658), (d, 720, 738)]
        words += _line(top, *tokens)
    return words


def test_side_by_side_panels_keep_their_own_labels() -> None:
    (table,) = parse_statement_tables(3, _two_panel_balance_sheet())
    assert table.statement_type is StatementType.FINANCIAL_POSITION
    by_label: dict[str, list[tuple[str, str]]] = {}
    for cell in table.cells:
        by_label.setdefault(cell.label, []).append((cell.value_text, cell.column_header))
    assert by_label["Share capital"] == [("1,000", "March 31, 2026"), ("900", "December 31, 2025")]
    assert by_label["Long investments"] == [("300", "March 31, 2026"), ("250", "December 31, 2025")]
    # A left-panel heading without values does not leak into the right panel's label.
    assert "Revenue reserves Long investments" not in by_label


def test_wrapped_label_continues_on_the_next_line() -> None:
    words = _line(
        40,
        ("STATEMENT", 57, 140),
        ("OF", 143, 155),
        ("FINANCIAL", 158, 220),
        ("POSITION", 223, 280),
    )
    words += _line(60, ("March", 300, 330), ("31,", 332, 348), ("2026", 350, 378))
    words += _line(70, ("(Rupees", 300, 340), ("'000)", 342, 370))
    words += _line(90, ("Total", 57, 80), ("assets", 83, 110), ("500", 360, 378))
    words += _line(102, ("Surplus", 57, 95), ("on", 98, 108), ("remeasurement", 111, 180))
    words += _line(114, ("to", 66, 75), ("fair", 78, 92), ("value", 95, 120), ("44", 366, 378))
    (table,) = parse_statement_tables(3, words)
    labels = [cell.label for cell in table.cells]
    assert labels == ["Total assets", "Surplus on remeasurement to fair value"]


def test_hyphen_in_a_label_is_not_a_value_column() -> None:
    words = _line(
        40,
        ("STATEMENT", 57, 140),
        ("OF", 143, 155),
        ("PROFIT", 158, 200),
        ("OR", 203, 215),
        ("LOSS", 218, 250),
    )
    words += _line(
        60,
        ("Quarter", 380, 420),
        ("ended", 423, 455),
        ("March", 458, 490),
        ("31,", 492, 505),
        ("2026", 508, 530),
    )
    words += _line(70, ("(Rupees", 400, 440), ("'000)", 442, 470))
    for index, (left, right, value) in enumerate(
        [("Turnover", "net", "1,000"), ("Final", "levies", "(5)"), ("Sales", "tax", "(9)")]
    ):
        words += _line(
            90 + index * 12, (left, 57, 100), ("-", 103, 107), (right, 110, 140), (value, 505, 530)
        )
    (table,) = parse_statement_tables(4, words)
    assert [c.label for c in table.cells] == ["Turnover - net", "Final - levies", "Sales - tax"]


def _profit_or_loss_with(*extra_header: list[Word], rows: list[list[Word]]) -> list[Word]:
    words = _line(
        40,
        ("STATEMENT", 57, 140),
        ("OF", 143, 155),
        ("PROFIT", 158, 200),
        ("OR", 203, 215),
        ("LOSS", 218, 250),
    )
    for header in extra_header:
        words += header
    for row in rows:
        words += row
    return words


def test_unit_line_without_apostrophe_is_not_a_data_row() -> None:
    # OCR often reads "(Rupees '000)" as "(Rupees 000)", which contains a number-like token.
    words = _profit_or_loss_with(
        _line(
            60,
            ("Quarter", 380, 420),
            ("ended", 423, 455),
            ("March", 458, 490),
            ("31,", 492, 505),
            ("2026", 508, 530),
        ),
        _line(70, ("(Rupees", 470, 500), ("000)", 503, 530)),
        rows=[_line(90, ("Revenue", 57, 100), ("1,000", 505, 530))],
    )
    (table,) = parse_statement_tables(4, words)
    assert table.unit_text == "(Rupees 000)"
    assert [c.label for c in table.cells] == ["Revenue"]


def test_period_subtitle_is_not_a_column_heading() -> None:
    words = _profit_or_loss_with(
        # The subtitle extends over the first value column.
        _line(
            55,
            ("FOR", 57, 75),
            ("THE", 78, 95),
            ("NINE", 98, 120),
            ("MONTH", 123, 150),
            ("PERIOD", 153, 185),
            ("ENDED", 188, 220),
            ("SEPTEMBER", 223, 290),
            ("30,", 293, 305),
            ("2026", 308, 330),
        ),
        _line(
            65,
            ("Three", 300, 325),
            ("month", 328, 350),
            ("ended", 353, 375),
            ("September", 300, 345),
            ("30,", 348, 360),
            ("2026", 363, 380),
        ),
        _line(75, ("(Rupees", 330, 360), ("'000)", 363, 380)),
        rows=[_line(90, ("Revenue", 57, 100), ("1,000", 355, 380))],
    )
    (table,) = parse_statement_tables(5, words)
    assert table.period_text is not None
    assert table.period_text.startswith("FOR THE NINE MONTH")
    assert "NINE" not in table.cells[0].column_header


def test_rule_line_dash_outside_columns_is_not_a_value() -> None:
    words = _profit_or_loss_with(
        _line(
            60,
            ("Quarter", 380, 420),
            ("ended", 423, 455),
            ("March", 458, 490),
            ("31,", 492, 505),
            ("2026", 508, 530),
        ),
        _line(70, ("(Rupees", 470, 500), ("'000)", 503, 530)),
        rows=[
            _line(90, ("Revenue", 57, 100), ("1,000", 505, 530)),
            _line(102, ("Other", 57, 85), ("income", 88, 120), ("-", 520, 530)),
            _line(114, ("-", 420, 424)),  # underline rule, under no column
            _line(126, ("Gross", 57, 85), ("profit", 88, 120), ("2,000", 505, 530)),
        ],
    )
    (table,) = parse_statement_tables(4, words)
    assert [(c.label, c.value_text) for c in table.cells] == [
        ("Revenue", "1,000"),
        ("Other income", "-"),
        ("Gross profit", "2,000"),
    ]


def test_adjacent_year_headings_stay_with_their_own_columns() -> None:
    # OCR boxes around years are wide, leaving a gap smaller than a word space.
    words = _profit_or_loss_with(
        _line(
            60, ("Quarter", 290, 330), ("ended", 333, 360), ("June", 362, 382), ("30,", 385, 396)
        ),
        _line(70, ("2026", 282, 342), ("2025", 349, 409)),
        _line(80, ("(Rupees", 330, 360), ("'000)", 363, 380)),
        rows=[_line(90, ("Revenue", 57, 100), ("1,000", 290, 336), ("900", 362, 404))],
    )
    (table,) = parse_statement_tables(4, words)
    assert [c.column_header for c in table.cells] == [
        "Quarter ended June 30, 2026",
        "Quarter ended June 30, 2025",
    ]


def test_rows_record_their_panel_and_section_heading() -> None:
    (table,) = parse_statement_tables(3, _two_panel_balance_sheet())
    cells = {(cell.label, cell.column_header): cell for cell in table.cells}
    share_capital = cells[("Share capital", "March 31, 2026")]
    assert (share_capital.panel, share_capital.section) == (0, None)
    general = cells[("General reserves", "March 31, 2026")]
    assert (general.panel, general.section) == (0, "Revenue reserves")
    # The left panel's heading is not the right panel's section.
    stock = cells[("Stock trade", "March 31, 2026")]
    assert (stock.panel, stock.section) == (1, None)


def test_a_wrapped_label_is_not_a_section_heading() -> None:
    words = _line(
        40,
        ("STATEMENT", 57, 140),
        ("OF", 143, 155),
        ("FINANCIAL", 158, 220),
        ("POSITION", 223, 280),
    )
    words += _line(60, ("March", 300, 330), ("31,", 332, 348), ("2026", 350, 378))
    words += _line(70, ("(Rupees", 300, 340), ("'000)", 342, 370))
    words += _line(80, ("EQUITY", 57, 100))
    words += _line(90, ("Share", 57, 80), ("capital", 83, 120), ("500", 360, 378))
    words += _line(102, ("Surplus", 57, 95), ("on", 98, 108), ("remeasurement", 111, 180))
    words += _line(114, ("to", 66, 75), ("fair", 78, 92), ("value", 95, 120), ("44", 366, 378))
    (table,) = parse_statement_tables(3, words)
    assert [(cell.label, cell.section) for cell in table.cells] == [
        ("Share capital", "EQUITY"),
        ("Surplus on remeasurement to fair value", "EQUITY"),
    ]


def test_a_stray_equals_sign_between_figures_is_ignored() -> None:
    words = _line(
        40,
        ("STATEMENT", 57, 140),
        ("OF", 143, 155),
        ("FINANCIAL", 158, 220),
        ("POSITION", 223, 280),
    )
    words += _line(
        60, ("March", 230, 260), ("31,", 262, 278), ("December", 295, 340), ("31,", 342, 358)
    )
    words += _line(70, ("2026", 255, 278), ("2025", 335, 358))
    words += _line(80, ("(Rupees", 280, 320), ("'000)", 322, 350))
    words += _line(
        90,
        ("Deposits", 57, 100),
        ("and", 103, 120),
        ("prepayments", 123, 190),
        ("1,773", 250, 278),
        ("=", 290, 296),
        ("1,515", 330, 358),
    )
    (table,) = parse_statement_tables(3, words)
    assert [(c.label, c.value_text) for c in table.cells] == [
        ("Deposits and prepayments", "1,773"),
        ("Deposits and prepayments", "1,515"),
    ]


def test_day_first_dates_a_ruled_unit_line_and_unheaded_notes() -> None:
    # OGDC-style: "AS AT 30 SEPTEMBER 2026", day-first column dates, the unit inside
    # a dash rule with a mangled "Note" heading, and note numbers in their own column.
    words = _line(
        40,
        ("STATEMENT", 44, 110),
        ("OF", 113, 125),
        ("FINANCIAL", 128, 180),
        ("POSITION", 183, 230),
    )
    words += _line(
        50,
        ("AS", 44, 55),
        ("AT", 57, 69),
        ("30", 71, 79),
        ("SEPTEMBER", 81, 133),
        ("2026", 136, 153),
    )
    words += _line(
        60, ("30", 284, 292), ("September", 295, 333), ("30", 363, 371), ("June", 373, 391)
    )
    words += _line(70, ("2026", 304, 321), ("2026", 368, 385))
    words += _line(80, ("--------N---o-t-e------(Rupees", 50, 350), ("'000)----------", 352, 400))
    words += _line(
        90, ("Share", 44, 63), ("capital", 65, 87), ("43,009", 300, 338), ("43,009", 364, 402)
    )
    words += _line(
        100, ("Reserves", 44, 74), ("4", 267, 271), ("35,210", 300, 338), ("35,293", 364, 402)
    )
    words += _line(
        110, ("Provisions", 44, 80), ("5", 267, 271), ("62,186", 300, 338), ("60,720", 364, 402)
    )

    (table,) = parse_statement_tables(2, words)

    assert table.unit_text == "(Rupees '000)"
    assert [(c.label, c.value_text, c.column_header, c.note_reference) for c in table.cells] == [
        ("Share capital", "43,009", "30 September 2026", None),
        ("Share capital", "43,009", "30 June 2026", None),
        ("Reserves", "35,210", "30 September 2026", "4"),
        ("Reserves", "35,293", "30 June 2026", "4"),
        ("Provisions", "62,186", "30 September 2026", "5"),
        ("Provisions", "60,720", "30 June 2026", "5"),
    ]
