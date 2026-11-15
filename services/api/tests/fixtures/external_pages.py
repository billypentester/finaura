"""SYNTHETIC third-party pages in the formats of the sources Finura reads.

Figures belong to the fictional SYNTH company and are not any vendor's data.
"""

import json


def ta_page(**datasets: list[dict[str, object]]) -> str:
    """A page whose RSC payload embeds ``datasets`` the way the site does."""
    # Compact, as the site serializes it.
    payload = json.dumps({"stock": {"symbol": "SYNTH", **datasets}}, separators=(",", ":"))
    half = len(payload) // 2  # the payload arrives in several pushes
    pushes = "".join(
        f"<script>self.__next_f.push([1,{json.dumps(chunk)}])</script>"
        for chunk in (payload[:half], payload[half:])
    )
    return f"<html><body>{pushes}</body></html>"


def table(*rows: tuple[str, ...]) -> str:
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    return f"<table>{body}</table>"


def psxt_page(*tables: str) -> str:
    return (
        '<div id="panel-overview">FY2099 999.99B</div>'
        f'<div id="panel-financials">{"".join(tables)}</div>'
        '<div id="panel-ratios"><table><tr><td>P/E</td><td>9.6</td></tr></table></div>'
    )


def sc_page(company_name: str) -> str:
    """A financials page naming the company the way the site does."""
    return (
        "<html><body><li>Snapshot / "
        f'<span id="ContentPlaceHolder1_lbl_companyname">{company_name}</span>'
        " / Yearly Financials Basic</li></body></html>"
    )


def sc_grid(*rows: dict[str, str]) -> dict[str, object]:
    """A grid's JSON response: one record per row label."""
    return {"d": list(rows)}
