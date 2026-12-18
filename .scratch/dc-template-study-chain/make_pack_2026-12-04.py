"""
Build defaults pack 2026-12-04 = 2026-12-03 byte-equal + the simple-cycle gas turbine rows (DC study chain 42).

Run from pypsa-gui/backend: python ../../.scratch/dc-template-study-chain/make_pack_2026-12-04.py
Sources: technology-data v0.14.0 outputs/costs_2030.csv rows `OCGT` (DEA sheet 52, 2025 EUR) and the DEA
workbook it ships, inputs/technology_data_for_el_and_dh.xlsx, sheet '52 OCGT - Natural gas', 2030 column.
"""

import csv
import io
import json
import shutil
from pathlib import Path

D = Path("services/library/defaults_pack/versions")
PREV, NEW = D / "2026-12-03", D / "2026-12-04"
TD = "https://raw.githubusercontent.com/PyPSA/technology-data/refs/tags/v0.14.0/outputs/costs_2030.csv"
XLSX = "https://raw.githubusercontent.com/PyPSA/technology-data/refs/tags/v0.14.0/inputs/technology_data_for_el_and_dh.xlsx"
TD_SRC = "Danish Energy Agency, inputs/technology_data_for_el_and_dh.xlsx"
SHEET = "Danish Energy Agency, Technology Data for Generation of Electricity and District Heating, sheet '52 OCGT - Natural gas'"
LABEL = "Simple-cycle gas turbine (open cycle, incl. aeroderivative)"
#: technology-data's 2015 -> 2025 EUR factor on this sheet: its 2030 investment 0.43524 MEUR/MW -> 581.3949 EUR/kW
#: (and variable O&M 4.5 -> 6.0111 EUR/MWh, the same factor to 5 digits).
FACTOR = 581.3949 / 435.24
START_COST = round(43 * FACTOR, 4)

# parameter, label tail, original_value, original_unit, unit, low, high, range_source, money?, source, url,
# illustrative, note
ROWS = [
    (
        "overnight",
        "overnight cost",
        "581.3949",
        "EUR/kW",
        "EUR/MW",
        "406.9764",
        "755.8134",
        "assumed",
        True,
        TD_SRC,
        TD,
        "false",
        "",
    ),
    (
        "fom_share",
        "fixed O&M (share of overnight cost per year)",
        "1.7795",
        "%/year",
        "share/year",
        "1.2456",
        "2.3134",
        "assumed",
        False,
        TD_SRC,
        TD,
        "false",
        "",
    ),
    (
        "lifetime",
        "lifetime",
        "25.0",
        "years",
        "years",
        "17.5",
        "32.5",
        "assumed",
        False,
        TD_SRC,
        TD,
        "false",
        "",
    ),
    (
        "efficiency",
        "efficiency at full load (electricity, annual average)",
        "0.41",
        "per unit",
        "per unit",
        "0.287",
        "0.533",
        "assumed",
        False,
        TD_SRC,
        TD,
        "false",
        "",
    ),
    (
        "vom",
        "variable O&M",
        "6.0111",
        "EUR/MWh",
        "EUR/MWh",
        "4.2078",
        "7.8144",
        "assumed",
        True,
        TD_SRC,
        TD,
        "false",
        "",
    ),
    (
        "min_load",
        "minimum stable load (share of full load)",
        "20",
        "%",
        "per unit",
        "20",
        "50",
        "source",
        False,
        f"{SHEET}, row 'Minimum load (% of full load)', 2030",
        XLSX,
        "false",
        "range high from the sheet's note I: the minimum emissions-compliant load is around 50 %",
    ),
    (
        "efficiency_min_load",
        "efficiency at minimum stable load",
        "0.35",
        "per unit",
        "per unit",
        "0.21",
        "0.38",
        "assumed",
        False,
        "assumed (generic engineering; no public figure in the cited catalogue)",
        "",
        "true",
        "DEA note B: efficiency at part load is on average about 15 % below full load; 0.41 x 0.85 = 0.35, "
        "low end half the full-load efficiency",
    ),
    (
        "start_time_warm",
        "warm start-up time",
        "5",
        "min",
        "h",
        "4.5",
        "6.5",
        "source",
        False,
        f"{SHEET}, row 'Warm start-up time (minutes)', 2030",
        XLSX,
        "false",
        "",
    ),
    (
        "start_time_cold",
        "cold start-up time",
        "10",
        "min",
        "h",
        "7",
        "11",
        "source",
        False,
        f"{SHEET}, row 'Cold start-up time (minutes)', 2030",
        XLSX,
        "false",
        "",
    ),
    (
        "ramp",
        "ramp rate (share of full load per minute)",
        "30",
        "%/min",
        "per unit/min",
        "15",
        "50",
        "source",
        False,
        f"{SHEET}, row 'Secondary regulation (% of full load per minute)', 2030",
        XLSX,
        "false",
        "",
    ),
    (
        "start_cost",
        "start-up cost per MW started",
        f"{START_COST}",
        "EUR/MW/start",
        "EUR/MW/start",
        f"{round(START_COST * 0.5, 4)}",
        f"{round(START_COST * 2, 4)}",
        "assumed",
        True,
        f"{SHEET}, row 'Startup cost (EUR/MW/startup)', 2030",
        XLSX,
        "false",
        f"43 EUR/MW/start in the sheet's 2015 EUR x {FACTOR:.6f}, the factor technology-data v0.14.0 applies to "
        "this sheet's 2030 investment (0.43524 MEUR/MW -> 581.3949 EUR/kW), so 2025 EUR",
    ),
]


def main() -> None:
    shutil.copytree(PREV, NEW)
    header = next(
        csv.reader(io.StringIO((PREV / "values.csv").read_text().splitlines()[0]))
    )
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=header, lineterminator="\n")
    for (
        param,
        tail,
        val,
        ounit,
        unit,
        lo,
        hi,
        rsrc,
        money,
        src,
        url,
        illus,
        note,
    ) in ROWS:
        w.writerow(
            {
                "key": f"scgt.investment.{param}",
                "technology": "scgt",
                "part": "investment",
                "basis": "per_MW",
                "capacity_basis": "output_electric",
                "includes_grid_connection": "unknown",
                "source_technology": "OCGT",
                "parameter": param,
                "label": f"{LABEL} {tail}",
                "original_value": val,
                "original_unit": ounit,
                "unit": unit,
                "range_low": lo,
                "range_high": hi,
                "range_source": rsrc,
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
    man["version"] = "2026-12-04"
    man["seeded_from"] = {
        "from": "2026-12-03",
        "why": "DC study chain 42 (owner decision DC-CHAIN-SCGT): a "
        "simple-cycle gas turbine (scgt) for the data-centre templates' committable candidate; "
        "every 2026-12-03 row is unchanged",
    }
    man["scgt_technology"] = {
        "library_version": "technology-data v0.14.0 (eur_year 2025) and the Danish Energy Agency catalogue it ships",
        "urls": [TD, XLSX],
        "rows": "one `investment` part: overnight, fom_share, lifetime, efficiency and vom from costs_2030.csv OCGT "
        "(DEA 52) in 2025 EUR; min_load, start_time_warm, start_time_cold, ramp and start_cost from DEA "
        "sheet '52 OCGT - Natural gas' (2030 column; the start cost from 2015 EUR by technology-data's "
        "factor for this sheet); efficiency_min_load assumed and illustrative (the catalogue states only "
        "that part-load efficiency is about 15 % lower)",
        "why": "DC study chain 42: the data-centre templates' committable simple-cycle gas turbine candidate "
        "(min stable load, start cost, start time, ramp, two-segment heat rate)",
    }
    (NEW / "manifest.json").write_text(
        json.dumps(man, indent=2, ensure_ascii=False) + "\n"
    )


if __name__ == "__main__":
    main()
