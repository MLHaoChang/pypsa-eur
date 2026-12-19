"""
Offline extraction of the DEA utility-scale Li-ion battery cells (LG-06).

Usage: python -I build_dea_storage_battery.py STORAGE_XLSX OUTPUT_JSON
Accepts only the DEA energy-storage data sheet whose sha256 is pinned below
(https://ens.dk/media/6589/download, version 0011, sheet 180 amended May 2025).
Reads cached values only; never fetches, evaluates formulas or follows links.
Every value keeps its sheet, cell and label. Raw workbook is not committed.
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook

SHA = "227c63de212697978815a0a6ed86d84527899d2ae309fd411a6a8490fe122405"
SHEET = "180 Lithium Ion Battery"
COLS = {2025: "D", 2030: "E", 2035: "F", 2040: "G", 2050: "H"}
FIELDS = {  # key -> (row, unit, text the label cell must contain)
    "unit_energy_mwh": (8, "MWh", "Energy storage capacity for one unit"),
    "unit_power_mw": (9, "MW", "Output power for one unit"),
    "rte_ac_pct": (11, "% AC round trip", "Round trip efficiency [%] AC"),
    "rte_dc_pct": (12, "% DC round trip", "Round trip efficiency [%] DC"),
    "charge_eff_pct": (13, "%", "Charge efficiency"),
    "discharge_eff_pct": (14, "%", "Discharge efficiency"),
    "self_discharge_pct_per_day": (15, "%/day", "Energy losses during storage"),
    "forced_outage_pct": (16, "%", "Forced outage"),
    "planned_outage_weeks": (17, "weeks/year", "Planned outage"),
    "technical_lifetime_years": (18, "years", "Technical lifetime"),
    "specific_investment_meur_per_mwh": (24, "MEUR2020/MWh", "Specific investment"),
    "energy_component_meur_per_mwh": (25, "MEUR2020/MWh", "energy component"),
    "power_component_meur_per_mw": (26, "MEUR2020/MW", "power component"),
    "other_costs_meur_per_mwh": (27, "MEUR2020/MWh", "other project costs"),
    "fixed_om_keur_per_mw_year": (28, "kEUR2020/MW/year", "Fixed O&M"),
    "variable_om_eur_per_mwh": (29, "EUR2020/MWh", "Variable O&M"),
    "cycle_life": (34, "cycles", "Lifetime in total number of cycles"),
}
NOTES = {"A_unit": 42, "B_crate": 43, "C_efficiency": 44, "G_lifetime": 48, "J_specific_investment": 51,
         "L_power_conversion": 53, "M_other_costs": 54, "N_fixed_om": 55, "O_variable_om": 56,
         "S_cycle_life": 60}
GENERAL_NOTE = 41


def main(src: str, out: str) -> None:
    raw = Path(src).read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA:
        raise SystemExit("workbook differs from the pinned DEA energy-storage release")
    wb = load_workbook(BytesIO(raw), data_only=True, keep_links=False)
    ws = wb[SHEET]
    notes = {k: {"cell": f"B{r}", "text": str(ws[f"B{r}"].value).strip()} for k, r in NOTES.items()}
    notes["general"] = {"cell": f"B{GENERAL_NOTE}", "text": str(ws[f"B{GENERAL_NOTE}"].value).strip()}
    entries = []
    for year, col in COLS.items():
        if int(ws[f"{col}2"].value) != year:
            raise SystemExit(f"{col}2 is not {year}")
        cells = {}
        for key, (row, unit, want) in FIELDS.items():
            v = ws[f"{col}{row}"].value
            if isinstance(v, str):  # a few source cells are numbers stored as text; keep both
                try:
                    num = float(v.strip())
                except ValueError:
                    raise SystemExit(f"{col}{row} is not numeric") from None
                if not math.isfinite(num):
                    raise SystemExit(f"{col}{row} is not a finite number")
                src_text, v = v, (int(num) if num == int(num) else num)
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                src_text = None
            else:
                raise SystemExit(f"{col}{row} is not numeric")
            if not math.isfinite(v):
                raise SystemExit(f"{col}{row} is not a finite number")
            label = str(ws[f"B{row}"].value).strip()
            if want.lower() not in label.lower():
                raise SystemExit(f"B{row} label {label!r} lacks {want!r}")
            cells[key] = {"cell": f"{col}{row}", "label_cell": f"B{row}", "label": label, "unit": unit, "value": v}
            if src_text is not None:
                cells[key]["source_text"] = src_text
        entries.append({"technology": "li-ion-utility", "projection_year": year, "sheet": SHEET,
                        "currency": "EUR", "currency_year": 2020, "price_basis": "real",
                        "cells": cells, "source_notes": notes})
    data = {"schema_version": 1, "reference_id": "eu-dea-2026-08-storage-battery",
            "publisher": "Danish Energy Agency", "source_release": "Technology Data for Energy Storage, version 0011, amended July 2026 (sheet 180 amended May 2025)",
            "source": {"url": "https://ens.dk/media/6589/download", "sha256": SHA,
                       "landing_page": "https://ens.dk/en/analyses-and-statistics/technology-data-energy-storage"},
            "licence": "CC-BY-4.0", "licence_url": "https://creativecommons.org/licenses/by/4.0/",
            "licence_evidence": "The storage workbook Intro sheet states Attribution 4.0 International; owner clearance DEA storage (common, 2026-10-21)",
            "attribution": "Danish Energy Agency technology catalogue for energy storage, version 0011; selected cached cells extracted by GridSpine. No endorsement is implied.",
            "modifications": "Selected cells of one sheet only; no conversion, interpolation, inflation or FX. Source prices are 2020 EUR (2024 prices deflated by 0.84, HICP).",
            "status": "display_only_battery_reference_not_project_defaults",
            "entries": entries}
    Path(out).write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
