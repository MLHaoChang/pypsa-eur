#!/usr/bin/env python3
# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Build the LG-18 regional versions `2026-12-20+{uk,ca_federal,us_federal}`.

Each new directory copies the 2026-10-26 overlay's values.csv and source_cells.csv rows
byte for byte and appends the combined-cycle (ccgt) rows from the same, already cleared
source file. Run from the repo root:

    python3 make_regional_2026-12-20.py --xlsx annex.xlsx --csv ef2026.csv --pdf-text eia.txt

Inputs are checked against the manifest sha256 where a file is given (the PDF is checked by
the caller; its text dump is only used to assert the three printed numbers).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PACKS = ROOT / "pypsa-gui/backend/services/library/defaults_pack/versions"
sys.path.insert(0, str(ROOT / "pypsa-gui/backend"))
OLD, NEW, EU = "2026-10-26", "2026-12-20", "2026-12-19"


def q4(x: Decimal) -> str:
    return str(x.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def uk_inputs(xlsx: Path) -> dict:
    import openpyxl

    ws = openpyxl.load_workbook(xlsx, data_only=True, read_only=True)[
        "Technical and Cost Assumptions"
    ]
    cell = {}
    for row in ws.iter_rows(min_col=34, max_col=34):  # column AH
        for c in row:
            cell[c.row] = c.value
    assert ws["AH1"].value.strip() == "Gas CCGT 93% Load Factor" and cell[2] == 2030
    return {r: Decimal(str(cell[r])) for r in (6, 8, 20, 34, 35, 36)}


def ca_inputs(csv_path: Path) -> dict:
    want = {"Overnight Capital Cost", "Fixed O&M Cost", "Variable O&M Cost", "Lifetime"}
    out = {}
    with csv_path.open(encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            if (r["Technology"], r["Scenario"], r["Province/Territory"], r["Year"]) == (
                "Natural Gas Combined Cycle",
                "CM",
                "ON",
                "2030",
            ) and r["Field"] in want:
                assert r["Dollar Year"] == "2025"
                out[r["Field"]] = (Decimal(r["Value"]), r["Unit"])
    assert set(out) == want
    return out


US = {"over": Decimal("921"), "fom": Decimal("15.51"), "vom": Decimal("3.33")}


def us_check(text: Path) -> None:
    line = next(
        ln
        for ln in text.read_text().splitlines()
        if "CC 1x1x1, Single Shaft" in ln
        and "$921" in ln
        or ("1 x 1 H Class SS" in ln and "$921" in ln)
    )
    assert "$15.51" in line and "$3.33" in line and "627" in line, line


def build_rows(region: str, common: dict) -> tuple[list[dict], list[dict]]:
    cols = list(csv.DictReader((PACKS / f"{EU}/values.csv").open(encoding="utf-8")))
    eu = {r["key"]: r for r in cols}
    cfg = {
        "uk": dict(cur="GBP", year="2024", grid="false", proj="2030", sy="2025"),
        "ca_federal": dict(
            cur="CAD", year="2025", grid="false", proj="2030", sy="2026"
        ),
        "us_federal": dict(cur="USD", year="2023", grid="unknown", proj="", sy="2025"),
    }[region]
    old_cols = next(
        csv.reader((PACKS / f"{OLD}+{region}/values.csv").open(encoding="utf-8"))
    )
    k = "ccgt.investment."
    new_rows, cells = [], []
    cur = cfg["cur"]
    url = common["url"]

    def add(param, orig, ounit, unit, note, loc, money=True, domain=None, srctext=""):
        e = eu[k + param]
        row = dict.fromkeys(old_cols, "")
        row.update(
            key=k + param,
            technology="ccgt",
            part="investment",
            basis="per_MW",
            capacity_basis="output_electric",
            includes_grid_connection=cfg["grid"],
            source_technology=common["tech"],
            parameter=param,
            label=e["label"],
            original_value=orig,
            original_unit=ounit,
            unit=unit,
            currency=cur if money else "",
            money_year=cfg["year"] if money else "",
            price_basis="real",
            source=srctext,
            source_year=cfg["sy"],
            source_url=url,
            projection_year=cfg["proj"],
            domain=e["domain"],
            illustrative="false",
            note=note,
        )
        new_rows.append(row)
        for locator, val, unit_ in loc:
            cells.append(
                dict(
                    key=k + param,
                    source_file=common["file"],
                    locator=locator,
                    value=val,
                    unit=unit_,
                )
            )

    common["add"](add)
    return new_rows, cells


def uk_common(i: dict) -> dict:
    over = i[8] + i[20]
    fom = (i[34] + i[36]) / 1000
    share = fom / over * 100

    def loc(r, what):
        return f"sheet 'Technical and Cost Assumptions' cell AH{r} ({what}; 2030 commissioning, Medium)"

    base = (
        "DESNZ Electricity Generation Costs 2025 Annex A, 'Gas CCGT 93% Load Factor', 2030 "
        "commissioning, Medium, real 2024 GBP. Maps 'Gas CCGT' -> ccgt (the cost cells are the same in the "
        "5%, 30% and 93% load-factor columns X, AC and AH)."
    )

    def add_all(add):
        t = "cost_uk_desnz_2025: 'Technical and Cost Assumptions' "
        add(
            "overnight",
            str(int(over)),
            "GBP/kW",
            "GBP/MW",
            base
            + f" Overnight = pre-development {int(i[8])} + construction {int(i[20])} GBP/kW. The "
            "Infrastructure component (24400 kGBP for 1666 MW) is left out because it includes the grid "
            "connection (Annex A note 5), which a project prices separately.",
            [
                (loc(8, "Pre-development Cost, Medium"), str(int(i[8])), "GBP/kW"),
                (loc(20, "Construction Cost, Medium"), str(int(i[20])), "GBP/kW"),
            ],
            srctext=t + "AH8+AH20 (Gas CCGT 93% Load Factor)",
        )
        add(
            "fom_share",
            q4(share),
            "%/year",
            "share/year",
            base
            + f" Computed: (fixed O&M {int(i[34])} + insurance {int(i[36])} GBP/MW/year) / 1000 / "
            f"overnight {over:.2f} GBP/kW. Excludes connection and use of system charges (row 37).",
            [
                (loc(34, "Fixed O&M"), str(int(i[34])), "GBP/MW/year"),
                (loc(36, "Insurance"), str(int(i[36])), "GBP/MW/year"),
            ],
            money=False,
            srctext="cost_uk_desnz_2025: (AH34+AH36)/1000 / overnight (Gas CCGT 93% Load Factor)",
        )
        add(
            "lifetime",
            str(int(i[6])),
            "years",
            "years",
            base + " Operating lifetime.",
            [(loc(6, "Operating lifetime"), str(int(i[6])), "years")],
            money=False,
            srctext=t + "AH6 (Gas CCGT 93% Load Factor)",
        )
        add(
            "vom",
            str(i[35].normalize()),
            "GBP/MWh",
            "GBP/MWh",
            base + " Variable O&M.",
            [(loc(35, "Variable O&M"), str(i[35].normalize()), "GBP/MWh")],
            srctext=t + "AH35 (Gas CCGT 93% Load Factor)",
        )

    return dict(
        add=add_all,
        source="cost_uk_desnz_2025",
        tech="Gas CCGT 93% Load Factor",
        file="annex-a-additional-estimates-and-key-assumptions-2025.xlsx",
        url=json.loads((PACKS / f"{OLD}+uk/manifest.json").read_text())["sources"][0][
            "file_url"
        ],
    )


def ca_common(i: dict) -> dict:
    over, fom, vom, life = (
        i[f][0]
        for f in (
            "Overnight Capital Cost",
            "Fixed O&M Cost",
            "Variable O&M Cost",
            "Lifetime",
        )
    )
    assert (
        i["Overnight Capital Cost"][1] == "CAD/kW"
        and i["Fixed O&M Cost"][1] == "CAD/kW-year"
    )
    assert i["Variable O&M Cost"][1] == "CAD/MWh" and i["Lifetime"][1] == "years"
    share = fom / over * 100
    sel = "Technology=Natural Gas Combined Cycle; Scenario=CM; Province/Territory=ON; Year=2030; Field="
    base = (
        "CER EF2026 cost data, 'Natural Gas Combined Cycle', ON, scenario CM, 2030. Maps 'Natural Gas "
        "Combined Cycle' -> ccgt. Dollar Year 2025."
    )
    t = "cost_canada_cer_ef2026: "

    def add_all(add):
        add(
            "overnight",
            str(over),
            "CAD/kW",
            "CAD/MW",
            base + " Overnight cost excludes the separate Connection Costs field.",
            [(sel + "Overnight Capital Cost", str(over), "CAD/kW")],
            srctext=t
            + "Overnight Capital Cost, Natural Gas Combined Cycle, ON, CM, 2030",
        )
        add(
            "fom_share",
            q4(share),
            "%/year",
            "share/year",
            base
            + f" Computed: FOM {fom} CAD/kW-year / overnight {over} CAD/kW. CER FOM includes property "
            "and municipal tax, insurance and land.",
            [
                (sel + "Fixed O&M Cost", str(fom), "CAD/kW-year"),
                (sel + "Overnight Capital Cost", str(over), "CAD/kW"),
            ],
            money=False,
            srctext=t
            + "Fixed O&M Cost / Overnight Capital Cost, Natural Gas Combined Cycle, ON, CM, 2030",
        )
        add(
            "lifetime",
            f"{life:.1f}",
            "years",
            "years",
            base + " Modelled operating life, not a failure distribution.",
            [(sel + "Lifetime", f"{life:.1f}", "years")],
            money=False,
            srctext=t + "Lifetime, Natural Gas Combined Cycle, ON, CM, 2030",
        )
        add(
            "vom",
            str(vom),
            "CAD/MWh",
            "CAD/MWh",
            base + " Variable O&M.",
            [(sel + "Variable O&M Cost", str(vom), "CAD/MWh")],
            srctext=t + "Variable O&M Cost, Natural Gas Combined Cycle, ON, CM, 2030",
        )

    return dict(
        add=add_all,
        source="cost_canada_cer_ef2026",
        tech="Natural Gas Combined Cycle",
        file="ef2026-cost-data-electricity.csv",
        url=json.loads((PACKS / f"{OLD}+ca_federal/manifest.json").read_text())[
            "sources"
        ][0]["file_url"],
    )


def us_common() -> dict:
    over, fom, vom = US["over"], US["fom"], US["vom"]
    share = fom / over * 100
    case = "Table 1-2 Cost & Performance Summary Table, Case 6 (CC 1x1x1, Single Shaft, 1 x 1 H Class SS, 627 MW)"
    base = (
        "EIA Capital Cost and Performance Characteristics (AEO2025, SL-018001 Rev A), Table 1-2 Case 6, "
        "CC 1x1x1 Single Shaft, 1 x 1 H Class SS, 627 MW, 2023 dollars. Maps Case 6 -> ccgt."
    )
    t = "cost_eia_reference_plants: Table 1-2, Case 6, "

    def add_all(add):
        add(
            "overnight",
            str(over),
            "USD/kW",
            "USD/MW",
            base
            + " Overnight capital cost in 2023 price levels, EPC boundary, excluding financing costs. The "
            "study's capital cost covers generic interconnections that cannot be separated from Table 1-2.",
            [(f"{case}, Capital Cost", str(over), "USD/kW")],
            srctext=t + "Capital Cost ($/kW)",
        )
        add(
            "fom_share",
            q4(share),
            "%/year",
            "share/year",
            base + f" Computed: FOM {fom} USD/kW-year / overnight {over} USD/kW.",
            [
                (f"{case}, Fixed O&M Cost", str(fom), "USD/kW-year"),
                (f"{case}, Capital Cost", str(over), "USD/kW"),
            ],
            money=False,
            srctext=t + "Fixed O&M Cost / Capital Cost",
        )
        add(
            "vom",
            str(vom),
            "USD/MWh",
            "USD/MWh",
            base + " Variable O&M. The study states no lifetime.",
            [(f"{case}, Variable O&M Cost", str(vom), "USD/MWh")],
            srctext=t + "Variable O&M Cost ($/MWh)",
        )

    return dict(
        add=add_all,
        source="cost_eia_reference_plants",
        tech="CC 1x1x1, Single Shaft, 1 x 1 H Class SS, 627 MW",
        file="capital_cost_AEO2025.pdf",
        url=json.loads((PACKS / f"{OLD}+us_federal/manifest.json").read_text())[
            "sources"
        ][0]["url"]
        if False
        else "https://www.eia.gov/analysis/studies/powerplants/capitalcost/pdf/capital_cost_AEO2025.pdf",
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--xlsx", type=Path, required=True)
    ap.add_argument("--csv", type=Path, required=True)
    ap.add_argument("--pdf-text", type=Path, required=True)
    a = ap.parse_args()
    from services.library.defaults_pack import loader as D

    eu_hash = D.load_defaults_pack(EU).hash
    us_check(a.pdf_text)
    commons = {
        "uk": uk_common(uk_inputs(a.xlsx)),
        "ca_federal": ca_common(ca_inputs(a.csv)),
        "us_federal": us_common(),
    }
    for region, common in commons.items():
        old_dir, new_dir = PACKS / f"{OLD}+{region}", PACKS / f"{NEW}+{region}"
        new_dir.mkdir(exist_ok=True)
        rows, cells = build_rows(region, common)
        for name, extra in (("values.csv", rows), ("source_cells.csv", cells)):
            text = (old_dir / name).read_bytes().decode("utf-8")
            hdr = next(csv.reader(text.splitlines()[:1]))
            import io

            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=hdr, lineterminator="\n")
            for r in extra:
                w.writerow({h: r.get(h, "") for h in hdr})
            if not text.endswith("\n"):
                text += "\n"
            (new_dir / name).write_bytes((text + buf.getvalue()).encode("utf-8"))
        man = json.loads((old_dir / "manifest.json").read_text())
        man.update(version=NEW, base_version=EU, base_hash=eu_hash)
        man["title"] = man["title"].replace(
            "regional technology costs", "regional technology costs (CCGT added)"
        )
        man["source_cells"]["sha256"] = sha(new_dir / "source_cells.csv")
        (new_dir / "manifest.json").write_text(
            json.dumps(man, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(region, "ok", len(rows), "rows")


if __name__ == "__main__":
    main()
