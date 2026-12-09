"""
Build defaults pack 2026-12-07 = 2026-12-04 byte-equal + the fuel-cell rows (DC study chain 03).

Run from pypsa-gui/backend: python ../../.scratch/dc-template-study-chain/make_pack_2026-12-07.py
Sources: the Danish Energy Agency workbook technology-data v0.14.0 ships, inputs/technology_data_for_el_and_dh.xlsx,
sheets '11 SOFC-CHP' (solid-oxide, natural gas) and '12 LT-PEMFC CHP' (low-temperature PEM, hydrogen), 2030 column,
in 2015 EUR, brought to 2025 EUR by technology-data's own factor for these sheets (its 2030 `fuel cell` investment,
sheet 12's 1.1 MEUR/MW, is 1469.3834 EUR/kW). Each fuel cell is two investment parts: the stack (replaced on its own
life) and the balance of plant (the plant's life). The stack's share of the investment and its life are assumed:
the sheets state neither (sheet 11, note D: "the stack may be exchanged several times during the life time of the
plant").
"""

import csv
import io
import json
import shutil
from pathlib import Path

D = Path("services/library/defaults_pack/versions")
PREV, NEW = D / "2026-12-04", D / "2026-12-07"
XLSX = "https://raw.githubusercontent.com/PyPSA/technology-data/refs/tags/v0.14.0/inputs/technology_data_for_el_and_dh.xlsx"
CAT = "Danish Energy Agency, Technology Data for Generation of Electricity and District Heating"
#: technology-data's 2015 -> 2025 EUR factor on these sheets: sheet 12's 1.1 MEUR/MW -> 1469.3834 EUR/kW.
FACTOR = 1469.3834 / 1100.0
#: Assumed (generic engineering): the stack's share of the overnight cost and its life in years.
STACK_SHARE = 0.30
STACK_LIFE = 5.0

TECHS = {
    "sofc": {
        "label": "Solid-oxide fuel cell (SOFC, natural gas)",
        "source_technology": "SOFC",
        "sheet": f"{CAT}, sheet '11 SOFC-CHP'",
        "overnight_meur": 2.0,
        "life": 20.0,
        "life_row": "Technical lifetime (years)",
        "fom_eur": 100000.0,
        "ops": [
            # parameter, label tail, value, original unit, unit, low, high, sheet row (None = assumed), note
            (
                "efficiency",
                "electric efficiency, average over a stack's life",
                "0.60",
                "per unit",
                "per unit",
                "0.52",
                "0.62",
                "Electricity efficiency (condensation mode for extraction plants), net (%), name "
                "plate",
                "",
            ),
            (
                "efficiency_degradation",
                "electric efficiency lost over one stack's life",
                "0.08",
                "per unit",
                "per unit",
                "0.04",
                "0.12",
                None,
                "the cited sheet's note B: the efficiency falls from 60 % new to 52 % at the stack's end of life "
                "(average 56 %), for 2015 stacks; assumed to hold for the 2030 stack",
            ),
            (
                "min_load",
                "minimum load (share of full load)",
                "70",
                "%",
                "per unit",
                "50",
                "80",
                "Minimum load (% of full load)",
                "",
            ),
            (
                "start_time_warm",
                "warm start-up time",
                "0.025",
                "h",
                "h",
                "0.01",
                "0.05",
                "Warm start-up time (hours)",
                "",
            ),
            (
                "start_time_cold",
                "cold start-up time",
                "25",
                "h",
                "h",
                "12",
                "48",
                "Cold start-up time (hours)",
                "",
            ),
        ],
    },
    "pemfc": {
        "label": "Low-temperature PEM fuel cell (hydrogen)",
        "source_technology": "LT-PEMFC",
        "sheet": f"{CAT}, sheet '12 LT-PEMFC CHP'",
        "overnight_meur": 1.1,
        "life": 10.0,
        "life_row": "Technical lifetime (years)",
        "fom_eur": 55000.0,
        "ops": [
            (
                "efficiency",
                "electric efficiency at full load",
                "0.50",
                "per unit",
                "per unit",
                "0.46",
                "0.53",
                "Electricity efficiency (condensation mode for extraction plants), net (%), name plate",
                "",
            ),
            (
                "efficiency_min_load",
                "electric efficiency at minimum load",
                "0.35",
                "per unit",
                "per unit",
                "0.30",
                "0.40",
                "Minimum load efficiency (%)",
                "",
            ),
            (
                "min_load",
                "minimum load (share of full load)",
                "10",
                "%",
                "per unit",
                "5",
                "20",
                "Minimum load (% of full load)",
                "",
            ),
            (
                "start_time_warm",
                "warm start-up time",
                "0.01",
                "h",
                "h",
                "0.005",
                "0.05",
                "Warm start-up time (hours)",
                "",
            ),
        ],
    },
}


def _rows(tech: str, t: dict) -> list[tuple]:
    """(part, parameter, label tail, value, original unit, unit, low, high, money, source, url, illustrative, note)."""
    total = round(t["overnight_meur"] * 1000.0 * FACTOR, 4)
    fom = round(100.0 * t["fom_eur"] / (t["overnight_meur"] * 1e6), 4)
    sheet = t["sheet"]
    inv = f"{sheet}, row 'Nominal investment (M€/MW)', 2030"
    out = []
    for part, share, tail in (
        ("stack", STACK_SHARE, "stack"),
        ("bop", 1.0 - STACK_SHARE, "balance of plant"),
    ):
        v = round(total * share, 4)
        note = (
            f"assumed split: {round(share * 100):g} % of the sheet's {t['overnight_meur']:g} MEUR/MW (2015 EUR) "
            f"x {FACTOR:.6f}, technology-data v0.14.0's own 2015-2025 factor for these sheets "
            f"(= {total:g} EUR/kW in all)"
        )
        out.append(
            (
                part,
                "overnight",
                f"{tail} overnight cost",
                f"{v}",
                "EUR/kW",
                "EUR/MW",
                f"{round(v * 0.7, 4)}",
                f"{round(v * 1.3, 4)}",
                True,
                inv,
                XLSX,
                "true",
                note,
            )
        )
        out.append(
            (
                part,
                "fom_share",
                f"{tail} fixed O&M (share of overnight cost per year)",
                f"{fom}",
                "%/year",
                "share/year",
                f"{round(fom * 0.7, 4)}",
                f"{round(fom * 1.3, 4)}",
                False,
                f"{sheet}, row 'Fixed O&M (€/MW/year)', 2030",
                XLSX,
                "false",
                "the sheet's fixed O&M over its nominal investment, applied to both parts",
            )
        )
    out.append(
        (
            "stack",
            "lifetime",
            "stack lifetime",
            f"{STACK_LIFE}",
            "years",
            "years",
            "3.0",
            "8.0",
            False,
            "assumed (generic engineering; no public figure in the cited catalogue)",
            "",
            "true",
            "a stationary stack's durability is of the order of 40,000 operating hours, about 5 years at a "
            "data centre's high capacity factor; the stack is re-bought on this life, the plant is not",
        )
    )
    out.append(
        (
            "bop",
            "lifetime",
            "balance of plant lifetime (the plant's)",
            f"{t['life']}",
            "years",
            "years",
            f"{round(t['life'] * 0.7, 1)}",
            f"{round(t['life'] * 1.3, 1)}",
            False,
            f"{sheet}, row '{t['life_row']}', 2030",
            XLSX,
            "false",
            "",
        )
    )
    for param, tail, val, ounit, unit, lo, hi, row, note in t["ops"]:
        src = (
            f"{sheet}, row '{row}', 2030"
            if row
            else (
                f"{sheet}, note B"
                if param == "efficiency_degradation"
                else "assumed (generic engineering; no public figure in the cited catalogue)"
            )
        )
        out.append(
            (
                "stack",
                param,
                tail,
                val,
                ounit,
                unit,
                lo,
                hi,
                False,
                src,
                XLSX,
                "false",
                note,
            )
        )
    return out


def main() -> None:
    shutil.copytree(PREV, NEW)
    header = next(
        csv.reader(io.StringIO((PREV / "values.csv").read_text().splitlines()[0]))
    )
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=header, lineterminator="\n")
    for tech, t in TECHS.items():
        for (
            part,
            param,
            tail,
            val,
            ounit,
            unit,
            lo,
            hi,
            money,
            src,
            url,
            illus,
            note,
        ) in _rows(tech, t):
            w.writerow(
                {
                    "key": f"{tech}.{part}.{param}",
                    "technology": tech,
                    "part": part,
                    "basis": "per_MW",
                    "capacity_basis": "output_electric",
                    "includes_grid_connection": "unknown",
                    "source_technology": t["source_technology"],
                    "parameter": param,
                    "label": f"{t['label']} {tail}",
                    "original_value": val,
                    "original_unit": ounit,
                    "unit": unit,
                    "range_low": lo,
                    "range_high": hi,
                    "range_source": "assumed",
                    "currency": "EUR" if money else "",
                    "money_year": "2025" if money else "",
                    "price_basis": "real",
                    "source": src,
                    "source_year": "2026",
                    "source_url": url,
                    "projection_year": "2030" if url else "",
                    "domain": {
                        "efficiency": "(0, 1]",
                        "efficiency_min_load": "(0, 1]",
                        "efficiency_degradation": "[0, 1]",
                        "min_load": "[0, 1]",
                        "fom_share": "[0, 1]",
                        "lifetime": "[1, inf)",
                    }.get(param, "[0, inf)"),
                    "illustrative": illus,
                    "derived_inputs": "",
                    "formula_id": "",
                    "note": note,
                }
            )
    with (NEW / "values.csv").open("a") as f:
        f.write(buf.getvalue())
    man = json.loads((PREV / "manifest.json").read_text())
    man["version"] = "2026-12-07"
    man["seeded_from"] = {
        "from": "2026-12-04",
        "why": "DC study chain 03: a solid-oxide (natural gas) and a PEM (hydrogen) fuel cell for the data-centre "
        "templates' fuel-cell candidate; every 2026-12-04 row is unchanged",
    }
    man["fuel_cell_technologies"] = {
        "library_version": "the Danish Energy Agency catalogue technology-data v0.14.0 ships (eur_year 2025)",
        "urls": [XLSX],
        "rows": "two investment parts each, `stack` and `bop` (balance of plant): the overnight cost from the sheets' "
        "2030 nominal investment in 2015 EUR by technology-data's factor for these sheets, split by an assumed "
        f"{round(STACK_SHARE * 100):g} % stack share; the fixed O&M share from the sheets' fixed O&M; the plant life "
        f"from the sheets; the stack life ({STACK_LIFE:g} years) assumed. Operating rows (efficiency, minimum load, "
        "start-up times; the SOFC's efficiency loss over a stack's life from sheet 11's note B; the PEM's minimum-load "
        "efficiency) under part `stack`, the fuel-cell module",
        "why": "DC study chain 03: the data-centre templates' extendable fuel-cell candidate, its stack re-bought on "
        "its own life in the finance case",
    }
    (NEW / "manifest.json").write_text(
        json.dumps(man, indent=2, ensure_ascii=False) + "\n"
    )


if __name__ == "__main__":
    main()
