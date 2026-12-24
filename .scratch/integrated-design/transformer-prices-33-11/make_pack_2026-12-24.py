# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Price the 33/11 kV transformers of 16 to 40 MVA from published 52 kV units and build defaults pack 2026-12-24.

Integrated design, issue 06, condition 7 (TRAFO-PRICE-1 and -2). Pack 2026-12-24 = 2026-12-22 byte-equal except the five
cost rows; its manifest pins the library's new sha256. Run once from the repository root on the library 2026-12-22 pins:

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
#: SEK (2022), 52/12-24 kV, by size in MVA: R-NR-T-2-4 to -7.
SEK = {16: 5706087, 20: 7455782, 25: 8190743, 40: 9967730}
#: Ei's own 24-36/12 kV rows of the same size, which cost more: row, SEK (2022).
OWN = {
    16: ("R-NR-T-1-4", 8260262),
    20: ("R-NR-T-1-5", 7540068),
    25: ("R-NR-T-1-6", 10940180),
}


def eur(sek):
    return int(round(sek * SEK_EUR, -2))


def note(mva, row):
    text = f"[EI-NVL] {row}, 52/12-24 kV {mva} MVA, {SEK[mva]} SEK (2022) -> EUR 2025. "
    if mva not in OWN:
        return text + ENDS
    own, sek = OWN[mva]
    return text + (
        f"Assumed: the next voltage class, because Ei asks more for the same unit at the lower voltage "
        f"(24-36/12 kV, {own}, {sek} SEK = {eur(sek)} EUR)"
    )


ENDS = "Assumed: Ei's list ends at 25 MVA for 24-36/12 kV, so the next voltage class stands in"
#: unit -> (EUR 2025, note)
PRICES = {
    "TR_33_11_16": (eur(SEK[16]), note(16, "R-NR-T-2-4")),
    "TR_33_11_20": (eur(SEK[20]), note(20, "R-NR-T-2-5")),
    "TR_33_11_25": (eur(SEK[25]), note(25, "R-NR-T-2-6")),
    "TR_33_11_31p5": (
        eur(SEK[25] * (31.5 / 25) ** (math.log(SEK[40] / SEK[25]) / math.log(40 / 25))),
        "[EI-NVL] 52/12-24 kV, log-log interpolation between R-NR-T-2-6 (25 MVA, 8190743 SEK) and R-NR-T-2-7 "
        "(40 MVA, 9967730 SEK), exponent 0.418, 2022 -> EUR 2025. " + ENDS,
    ),
    "TR_33_11_40": (eur(SEK[40]), note(40, "R-NR-T-2-7")),
}


#: The library's header paragraph, before the one on the discount rate.
HEADER = """\
# The 33/11 kV units of 16 to 40 MVA (2026-12-24, integrated design 06) cost what
# [EI-NVL] asks for the next voltage class, 52/12-24 kV. They are tagged `assumed`
# although the figures are published: the class is not the unit's own. Ei's own
# 24-36/12 kV rows ask more for the same unit at 16, 20 and 25 MVA, and end there.
# The reference-cost document above still shows the earlier prices of these five.
#
"""
BEFORE = "# The discount rate is unchanged"


def library(text):
    assert text.count(BEFORE) == 1
    text = text.replace(BEFORE, HEADER + BEFORE)
    for unit, (price, why) in PRICES.items():
        start = text.index(f"  - id: {unit}\n")
        a = text.index("    capex_eur: ", start)
        b = text.index("\n", a)
        text = (
            text[:a]
            + f"    capex_eur: {{value: {price}, source: assumed, note: {json.dumps(why)}}}"
            + text[b:]
        )
    return text


def values(body):
    lines = body.split("\n")
    header = next(csv.reader([lines[0]]))
    for unit, (price, why) in PRICES.items():
        key = f"transformer.{unit.lower()}.investment.overnight"
        (i,) = [k for k, line in enumerate(lines) if line.startswith(key + ",")]
        row = dict(zip(header, next(csv.reader([lines[i]]))))
        assert write(row, header) == lines[i]
        row |= {
            "original_value": str(float(price)),
            "note": why,
            # As every assumed campus cost of the pack; the note names the published row.
            "source": "assumed (gridspine campus_assets.yaml)",
            "source_year": "2026",
            "source_url": "",
            "illustrative": "true",
        }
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
        "integrated design 06 (TRAFO-PRICE-1 and -2): the 33/11 kV transformers of 16 to 40 MVA take published prices "
        "of the 52/12-24 kV class"
    )
    man["version"] = NEW
    seed["from"], seed["why"] = PREV, f"{why}; every other {PREV} row is unchanged"
    seed["campus_equipment"]["sha256"] = hashlib.sha256(LIB.read_bytes()).hexdigest()
    man["campus_33_11_prices"] = {
        "from": PREV,
        "why": f"{why}, Ei Normvärdeslista rows R-NR-T-2-4, R-NR-T-2-5, R-NR-T-2-6 and R-NR-T-2-7, tagged assumed; every other {PREV} row, the "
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
