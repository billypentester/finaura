"""SYNTHETIC third-party pages in the formats of the sources Finura reads.

Figures belong to the fictional SYNTH company and are not any vendor's data.
"""

import json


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


def sa_page(**arrays: list[object]) -> str:
    """A statement page embedding ``arrays`` the way the site does (a JavaScript object)."""

    def literal(value: object) -> str:
        if value is None:
            return "null"
        if isinstance(value, str):
            return json.dumps(value)
        return str(value)

    body = ",".join(
        f"{key}:[{','.join(literal(v) for v in values)}]" for key, values in arrays.items()
    )
    return (
        '<html><body><script>const data=[{type:"data",data:{info:{symbol:"SYNTH"},'
        f"financialData:{{{body}}},map:[],sources:{{spg:true}}}}}}]</script></body></html>"
    )
