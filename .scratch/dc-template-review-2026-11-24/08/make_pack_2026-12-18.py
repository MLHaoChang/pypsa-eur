"""
Build defaults pack 2026-12-18 (DC review 08 PR2): 2026-12-13 byte for byte, plus the three
`harmonic_filter.investment.*` rows appended. Run from the repo root.
"""

import csv
import io
import json
import shutil
from pathlib import Path

V = Path("pypsa-gui/backend/services/library/defaults_pack/versions")
PREV, NEW = V / "2026-12-13", V / "2026-12-18"
shutil.copytree(PREV, NEW)
EI = "https://ei.se/download/18.61d7efeb18b048db98c4e48/1697184391450/Normv%C3%A4rdeslista-2024-2027.xlsx"
BASE = dict(
    technology="harmonic_filter",
    part="investment",
    basis="per_Mvar",
    capacity_basis="not_applicable",
    includes_grid_connection="false",
    source_technology="",
    price_basis="real",
    projection_year="",
    derived_inputs="",
    formula_id="",
)
ROWS = [
    dict(
        BASE,
        key="harmonic_filter.investment.overnight",
        parameter="overnight",
        label="Harmonic filter (single-tuned or C-type) overnight cost per fundamental Mvar",
        original_value="18920.0",
        original_unit="EUR/Mvar",
        unit="EUR/Mvar",
        range_low="9460.0",
        range_high="28380.0",
        range_source="assumed",
        currency="EUR",
        money_year="2025",
        source="assumed; twice the per-Mvar cost of the Ei Normvärdeslista elnät 2024-2027 33 kV 10 Mvar "
        "capacitor bank CAP_33_10M (EUR 94,600 / 10 Mvar = EUR 9,460/Mvar, 2025 EUR) for the tuning "
        "reactor, damping resistor and filter protection; range low the capacitor bank alone (1x), "
        "high 3x for a C-type's auxiliary capacitor C2 and resistor",
        source_year="2023",
        source_url=EI,
        domain="[0, inf)",
        illustrative="true",
        note="No public per-Mvar price for a tuned harmonic filter was found; replace with a vendor quote. "
        "Bay and switchgear not included (priced as switchgear)",
    ),
    dict(
        BASE,
        key="harmonic_filter.investment.lifetime",
        parameter="lifetime",
        label="Harmonic filter lifetime",
        original_value="25.0",
        original_unit="years",
        unit="years",
        range_low="",
        range_high="",
        range_source="",
        currency="",
        money_year="",
        source="assumed (as the campus capacitor banks)",
        source_year="2026",
        source_url="",
        domain="[1, inf)",
        illustrative="true",
        note="no source found for a harmonic filter's lifetime",
    ),
    dict(
        BASE,
        key="harmonic_filter.investment.fom_share",
        parameter="fom_share",
        label="Harmonic filter fixed O&M (share of overnight cost per year)",
        original_value="0.015",
        original_unit="share/year",
        unit="share/year",
        range_low="",
        range_high="",
        range_source="",
        currency="",
        money_year="",
        source="Danish Energy Agency, Technology Data for Energy Transport v0008 (Table 13)",
        source_year="2025",
        source_url="https://ens.dk/media/7680/download",
        domain="[0, 1]",
        illustrative="false",
        note="[DEA-TRANS] Table 13, onshore AC substation, 1.5 % of capex a year",
    ),
]
values = NEW / "values.csv"
text = values.read_text()
header = next(csv.reader([text.splitlines()[0]]))
buf = io.StringIO()
w = csv.DictWriter(buf, fieldnames=header, lineterminator="\n")
for r in ROWS:
    w.writerow(r)
values.write_text(text + buf.getvalue())
m = json.loads((PREV / "manifest.json").read_text())
m["version"] = "2026-12-18"
m["seeded_from"] = {
    "from": "2026-12-13",
    "why": "DC review 08: the harmonic filter price per fundamental Mvar "
    "(assumed, 2025 EUR) with its lifetime and fixed O&M; every 2026-12-13 row is unchanged",
}
m["harmonic_filter_price"] = {
    "from": "2026-12-13",
    "rows": [r["key"] for r in ROWS],
    "money_year": 2025,
    "why": "three new rows, harmonic_filter.investment.* (EUR per fundamental Mvar); "
    "the overnight cost is assumed from a public capacitor-bank cost; every "
    "2026-12-13 row, the finance defaults, tariffs and load profiles are unchanged",
    "build_script": ".scratch/dc-template-review-2026-11-24/08/make_pack_2026-12-18.py",
}
(NEW / "manifest.json").write_text(json.dumps(m, indent=2, ensure_ascii=False) + "\n")
