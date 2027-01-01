"""
Offline extraction of the DEA electrolyser lifecycle-boundary cells (LG-07).

Usage: python -I build_dea_h2_lifecycle.py FUELS_XLSX OUTPUT_JSON
Accepts only the DEA renewable-fuels workbook whose sha256 is pinned below
(https://ens.dk/media/6444/download). Reads cached values only; never fetches,
evaluates formulas or follows links. Every value keeps its sheet, cell and label.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from openpyxl import load_workbook

SHA = "07ac3ef166883591a438e739ac69c7768b5419964abdd43e668130bd7a55ffee"
SHEETS = {"electrolysis-aec-100mw": "80 AEC 100 MW", "electrolysis-pem-100mw": "80 PEMEC 100 MW"}
COLS = {2025: "C", 2030: "D", 2035: "E", 2040: "F", 2050: "G"}
FIELDS = {  # key -> (row, unit)
    "plant_size_mw_input": (7, "MW input_e"),
    "stack_kwh_per_kg": (11, "kWh/kgH2"),
    "stack_bop_kwh_per_kg": (12, "kWh/kgH2"),
    "water_kg_per_mwh_input": (13, "kg/MWh input_e"),
    "lhv_efficiency_pct": (15, "% of total input_e"),
    "hhv_efficiency_pct": (16, "% of total input_e"),
    "heat_output_pct": (17, "% of total input_e"),
    "h2_kg_per_mwh_input": (20, "kg/MWh input_e"),
    "forced_outage_pct": (21, "%"),
    "planned_outage_days": (22, "days/year"),
    "plant_lifetime_years": (23, "years"),
    "stack_replacement_interval_h": (24, "hours"),
    "investment_eur_per_kw_input": (27, "EUR2025/kW total input_e"),
    "stack_eur_per_kw_input": (28, "EUR2025/kW total input_e"),
    "bop_eur_per_kw_input": (30, "EUR2025/kW total input_e"),
    "compression_eur_per_kw_input": (31, "EUR2025/kW total input_e"),
    "fixed_om_pct_of_investment": (38, "% of specific investment/year"),
    "degradation_pct_per_1000h": (52, "%/1000 h"),
}
LABELS = {  # text each label cell must contain, so a re-extraction from a moved sheet fails loudly
    "plant_size_mw_input": "[MW input_e]", "stack_kwh_per_kg": "stack level", "stack_bop_kwh_per_kg": "stack+BOP",
    "water_kg_per_mwh_input": "[kg/MWh input_e]", "lhv_efficiency_pct": "LHV", "hhv_efficiency_pct": "HHV",
    "heat_output_pct": "Heat output", "h2_kg_per_mwh_input": "[kg/MWh input_e]", "forced_outage_pct": "Forced outage",
    "planned_outage_days": "Planned outage", "plant_lifetime_years": "lifetime of plant",
    "stack_replacement_interval_h": "stack replacement [h]", "investment_eur_per_kw_input": "Specific investment [€/kW",
    "stack_eur_per_kw_input": "electrolyser stack [€/kW", "bop_eur_per_kw_input": "BOP [€/kW",
    "compression_eur_per_kw_input": "compression [€/kW", "fixed_om_pct_of_investment": "Fixed O&M",
    "degradation_pct_per_1000h": "Degradation rate [%/1000 h]",
}
NOTES = {"D_bop_boundary": 64, "E_heating_values": 65, "O_compression": 75, "P_stack_replacement": 76}
VOM_ROW = 39


def main(src: str, out: str) -> None:
    raw = Path(src).read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA:
        raise SystemExit("workbook differs from the pinned DEA renewable-fuels release")
    from io import BytesIO
    wb = load_workbook(BytesIO(raw), data_only=True, read_only=False, keep_links=False)
    entries = []
    for tech, sheet in SHEETS.items():
        ws = wb[sheet]
        notes = {k: {"cell": f"B{r}", "text": str(ws[f"B{r}"].value).strip()} for k, r in NOTES.items()}
        for year, col in COLS.items():
            if int(ws[f"{col}3"].value) != year:
                raise SystemExit(f"{sheet} {col}3 is not {year}")
            cells = {}
            for key, (row, unit) in FIELDS.items():
                v = ws[f"{col}{row}"].value
                if not isinstance(v, (int, float)):
                    raise SystemExit(f"{sheet} {col}{row} is not numeric")
                label = str(ws[f"B{row}"].value).strip()
                if LABELS[key] not in label:
                    raise SystemExit(f"{sheet} B{row} label {label!r} lacks {LABELS[key]!r}")
                cells[key] = {"cell": f"{col}{row}", "label_cell": f"B{row}",
                              "label": str(ws[f"B{row}"].value).strip(), "unit": unit, "value": v}
            vom = ws[f"{col}{VOM_ROW}"].value
            entries.append({"technology": tech, "projection_year": year, "sheet": sheet,
                            "currency": "EUR", "currency_year": 2025, "price_basis": "real",
                            "cells": cells,
                            "variable_om": {"cell": f"{col}{VOM_ROW}", "label": str(ws[f"B{VOM_ROW}"].value).strip(),
                                            "source_value": str(vom), "established": False},
                            "source_notes": notes})
    data = {"schema_version": 1, "reference_id": "eu-dea-2026-08-h2-lifecycle",
            "publisher": "Danish Energy Agency and Energinet", "source_release": "August 2026",
            "source": {"url": "https://ens.dk/media/6444/download", "sha256": SHA,
                       "landing_page": "https://ens.dk/en/analyses-and-statistics/technology-data-renewable-fuels"},
            "licence": "CC-BY-4.0", "licence_url": "https://creativecommons.org/licenses/by/4.0/",
            "licence_evidence": "The renewable-fuels workbook Intro sheet states Attribution 4.0 International; owner clearance DEA-FUELS (common, 2026-10-21)",
            "attribution": "Danish Energy Agency / Energinet technology catalogues, August 2026; selected cached cells extracted and transformed by GridSpine. No endorsement is implied.",
            "modifications": "Selected cells of two sheets only; no conversion, interpolation, inflation or FX. Stack replacement cost is not published by the source and is not established here. Corrected 2026-12-31: the electrolysis entries were labelled 2020 money; the workbook's Intro sheet says 'All cost data is in 2020 EURO. Except the chapters on pyrolysis and electrolysis which are in 2025 EURO', so they now state 2025. No price changed.",
            "status": "display_only_lifecycle_boundary_not_project_defaults",
            "entries": entries}
    Path(out).write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
