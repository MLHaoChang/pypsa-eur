# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Price the 31.5 and 40 MVA 33/11 kV transformers from published units and build defaults pack 2026-12-24 from it.

Integrated design, issue 06, condition 7 (TRAFO-PRICE-1). Pack 2026-12-24 = 2026-12-22 byte-equal except the two cost
rows; its manifest pins the library's new sha256. Run once from the repository root on the library 2026-12-22 pins:

    python .scratch/integrated-design/transformer-prices-33-11/make_pack_2026-12-24.py
"""

import csv
import hashlib
import io
import json
import math
import shutil
from pathlib import Path

NEW, PREV = "2026-12-24", "2026-12-22"
LIB = Path("gridspine/templates/data/campus_assets.yaml")
VERSIONS = Path("pypsa-gui/backend/services/library/defaults_pack/versions")
EI_URL = (
    "https://ei.se/download/18.61d7efeb18b048db98c4e48/1697184391450/"
    "Normv%C3%A4rdeslista-2024-2027.xlsx"
)
SEK_EUR = 0.10378  # 1 SEK (2022) in EUR (2025), the library's own conversion
R26, R27 = (
    8190743,
    9967730,
)  # SEK, 52/12-24 kV: 25 MVA (R-NR-T-2-6) and 40 MVA (R-NR-T-2-7)

WHY = (
    "Assumed: Ei's list ends at 25 MVA for 24-36/12 kV, so the next voltage class stands in. It is the cheaper one "
    "at 25 MVA too (850000 against 1135400 EUR), which is why this unit costs less than TR_33_11_25"
)
#: unit -> (EUR 2025, note)
PRICES = {
    "TR_33_11_31p5": (
        R26 * (31.5 / 25) ** (math.log(R27 / R26) / math.log(40 / 25)),
        "[EI-NVL] 52/12-24 kV, log-log interpolation between R-NR-T-2-6 (25 MVA, 8190743 SEK) and R-NR-T-2-7 "
        "(40 MVA, 9967730 SEK), exponent 0.418, 2022 -> EUR 2025. " + WHY,
    ),
    "TR_33_11_40": (
        R27,
        "[EI-NVL] R-NR-T-2-7, 52/12-24 kV 40 MVA, 9967730 SEK (2022) -> EUR 2025. "
        + WHY,
    ),
}
PRICES = {u: (int(round(sek * SEK_EUR, -2)), note) for u, (sek, note) in PRICES.items()}


def library(text):
    for unit, (eur, note) in PRICES.items():
        start = text.index(f"  - id: {unit}\n")
        a = text.index("    capex_eur: ", start)
        b = text.index("\n", a)
        text = (
            text[:a]
            + f"    capex_eur: {{value: {eur}, source: assumed, note: {json.dumps(note)}}}"
            + text[b:]
        )
    return text


def values(body):
    lines = body.split("\n")
    header = next(csv.reader([lines[0]]))
    for unit, (eur, note) in PRICES.items():
        key = f"transformer.{unit.lower()}.investment.overnight"
        (i,) = [k for k, line in enumerate(lines) if line.startswith(key + ",")]
        row = dict(zip(header, next(csv.reader([lines[i]]))))
        assert write(row, header) == lines[i]
        row |= {"original_value": str(float(eur)), "note": note}
        lines[i] = write(row, header)
    return "\n".join(lines)


def write(row, header):
    buf = io.StringIO()
    csv.DictWriter(buf, header, lineterminator="").writerow(row)
    return buf.getvalue()


def main():
    previous = VERSIONS / PREV / "manifest.json"
    man = json.loads(previous.read_text(encoding="utf-8"))
    seed = man["seeded_from"]
    assert (
        hashlib.sha256(LIB.read_bytes()).hexdigest()
        == seed["campus_equipment"]["sha256"]
    ), f"run on the library {PREV} pins"
    LIB.write_text(
        library(LIB.read_text(encoding="utf-8")), encoding="utf-8", newline="\n"
    )

    shutil.copytree(VERSIONS / PREV, VERSIONS / NEW)
    csv_path = VERSIONS / NEW / "values.csv"
    csv_path.write_bytes(values(csv_path.read_bytes().decode("utf-8")).encode("utf-8"))

    why = (
        "integrated design 06 (TRAFO-PRICE-1): the 33/11 kV transformers of 31.5 and 40 MVA take published prices of "
        "the 52/12-24 kV class instead of an extrapolation"
    )
    man["version"] = NEW
    seed["from"], seed["why"] = PREV, f"{why}; every other {PREV} row is unchanged"
    seed["campus_equipment"]["sha256"] = hashlib.sha256(LIB.read_bytes()).hexdigest()
    man["campus_33_11_prices"] = {
        "from": PREV,
        "why": f"{why}, Ei Normvärdeslista rows R-NR-T-2-6 and R-NR-T-2-7, tagged assumed; every other {PREV} row, the "
        "finance defaults, tariffs and load profiles are unchanged",
        "rows": [f"transformer.{u.lower()}.investment.overnight" for u in PRICES],
        "source": EI_URL,
    }
    ascii_only = previous.read_text(encoding="utf-8").isascii()
    (VERSIONS / NEW / "manifest.json").write_text(
        json.dumps(man, indent=2, ensure_ascii=ascii_only) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
