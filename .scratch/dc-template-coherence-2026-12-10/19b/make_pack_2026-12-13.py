"""
Build defaults pack 2026-12-13 (DC template coherence 19b): 2026-12-07 plus the
data-centre IT hardware price per GPU. Every 2026-12-07 row, the finance defaults,
tariffs and load profiles are copied byte for byte. Run from the repository root.
"""

import csv
import io
import json
import pathlib
import shutil

ROOT = pathlib.Path("pypsa-gui/backend/services/library/defaults_pack/versions")
PREV, NEW = ROOT / "2026-12-07", ROOT / "2026-12-13"

USD_PER_EUR = (
    1.13  # ECB euro reference rate, 2025 annual average (the pack's facility row)
)
H100 = 320034.00 / 8  # Exxact TS4-193475697, 8x H100 SXM5, starting price
B200 = 462429.00 / 8  # Exxact TS4-154079096, 8x B200, starting price

ROW = {
    "key": "dc-business-case.it_hardware.overnight",
    "technology": "dc-business-case",
    "part": "",
    "basis": "",
    "capacity_basis": "not_applicable",
    "includes_grid_connection": "false",
    "source_technology": "",
    "parameter": "overnight",
    "label": "IT hardware (GPU servers) capex per GPU",
    "original_value": f"{round(H100 / USD_PER_EUR, 1)}",
    "original_unit": "EUR",
    "unit": "EUR/unit",
    "range_low": f"{round(H100 / USD_PER_EUR, 1)}",
    "range_high": f"{round(B200 / USD_PER_EUR, 1)}",
    "range_source": "assumed",
    "currency": "EUR",
    "money_year": "2026",
    "price_basis": "real",
    "source": (
        "assumed; Exxact Corporation, TensorEX 8U HGX H100 server TS4-193475697 public list "
        "price (starting price USD 320,034 for 8x H100 SXM5 80GB, accessed 2026-12-13): "
        "USD 40,004 per GPU; range high Exxact TensorEX 10U HGX B200 TS4-154079096 (starting "
        "price USD 462,429 for 8 GPUs): USD 57,804 per GPU; 2026 USD converted at 1.13 USD/EUR "
        "(ECB euro reference rate, 2025 annual average, the latest full year), so 2026 EUR, "
        "not deflated to 2025"
    ),
    "source_year": "2026",
    "source_url": "https://www.exxactcorp.com/Exxact-TS4-193475697-E193475697",
    "projection_year": "",
    "domain": "[0, inf)",
    "illustrative": "true",
    "derived_inputs": "",
    "formula_id": "",
    "note": (
        "Per GPU, the whole server (CPUs, memory, storage, networking cards) divided by its "
        "8 GPUs; racks, the cluster network and the facility excluded. Vendor starting prices "
        "for a single server: large buyers pay less. H100, the GPU the preset's kW per GPU "
        "(DGX H100) describes"
    ),
}


def main() -> None:
    if NEW.exists():
        shutil.rmtree(NEW)
    shutil.copytree(PREV, NEW)
    with (PREV / "values.csv").open(newline="") as f:
        fields = next(csv.reader(f))
    buf = io.StringIO()
    csv.DictWriter(buf, fieldnames=fields, lineterminator="\n").writerow(ROW)
    prev = (PREV / "values.csv").read_bytes()
    sep = b"" if prev.endswith(b"\n") else b"\n"
    (NEW / "values.csv").write_bytes(prev + sep + buf.getvalue().encode())
    m = json.loads((PREV / "manifest.json").read_text())
    m["version"] = "2026-12-13"
    m["seeded_from"] = {
        "from": "2026-12-07",
        "why": "DC template coherence 19b: the data-centre IT hardware price per GPU for the "
        "GPU-cloud business-case preset; every 2026-12-07 row is unchanged",
    }
    m["dc_it_hardware_price"] = {
        "from": "2026-12-07",
        "why": "one new row, dc-business-case.it_hardware.overnight (EUR per GPU), assumed with "
        "a public list-price source, a year and a range; every 2026-12-07 row, the finance "
        "defaults, tariffs and load profiles are unchanged",
        "build_script": ".scratch/dc-template-coherence-2026-12-10/19b/make_pack_2026-12-13.py",
    }
    (NEW / "manifest.json").write_text(
        json.dumps(m, indent=2, ensure_ascii=False) + "\n"
    )


if __name__ == "__main__":
    main()
