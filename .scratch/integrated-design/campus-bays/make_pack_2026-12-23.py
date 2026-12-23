# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Give every switchgear bay of the campus library its rated current and build defaults pack 2026-12-23 from it.

Finding E6-10, owner decision BAY-1. No price changes: pack 2026-12-23 = 2026-12-19 byte-equal but for the manifest,
which pins the library's new sha256. Run once from the repository root on the library that 2026-12-19 pins:

    python .scratch/integrated-design/campus-bays/make_pack_2026-12-23.py
"""

import hashlib
import json
import re
import shutil
from pathlib import Path

NEW, PREV = "2026-12-23", "2026-12-19"
LIB = Path("gridspine/templates/data/campus_assets.yaml")
VERSIONS = Path("pypsa-gui/backend/services/library/defaults_pack/versions")
GE_URL = (
    "https://www.gevernova.com/grid-solutions/hvmv_equipment/catalog/GL310-311-312s.htm"
)
ABB_URL = (
    "https://library.e.abb.com/public/40813c97d07812bdc1257b13005735d2/"
    "Guide_UNIGEAR(en)_1VLM000005%20Rev4.pdf"
)
SOURCES = f"""\
#   [GE-GL31XS] GE Vernova, "GL 310 S, GL 311 S & GL 312 S", catalogue page of
#               live-tank circuit breakers: rated normal current 3150 A at 100,
#               123 and 145 kV. Read on 2026-12-23.
#               {GE_URL}
#   [ABB-UG]    ABB, "UniGear" technical guide, 1VLM000005 Rev. 4, section 6.3:
#               12 kV circuit-breakers VD4/P 12 with rated normal currents of
#               630, 1250, 1600, 2000, 2500, 3150 and 4000 A at 40 °C. Read on
#               2026-12-23.
#               {ABB_URL}
"""
HV = (
    '{value: 3.15, source: datasheet, note: "rated normal current of a 123/145 kV circuit breaker, [GE-GL31XS]; '
    '[EI-NVL] gives no rated current for the bay it prices"}'
)
MV = (
    '{value: 1.25, source: assumed, note: "[EI-NVL] gives no rated current for the bay it prices; 1250 A is a '
    'standard circuit-breaker rating in [ABB-UG], whose series goes from 630 to 4000 A"}'
)
WHY = (
    "E6-10 (owner decision BAY-1): each switchgear bay of the campus library gains its rated current (i_rated_ka), "
    "so a feeder above it gets more bays; no price changes, every 2026-12-19 row is unchanged"
)


def add_ratings(text: str) -> str:
    head, tail = text.split("\nswitchgear:\n")
    at = head.index("#   [EI-NVL]")
    head = head[:at] + SOURCES + head[at:]
    out = []
    for block in re.split(r"(?m)^(?=  - id: )", tail):
        kv = re.search(r"vn_kv: \{value: ([\d.]+)", block)
        rating = HV if kv and float(kv[1]) > 36 else MV
        out.append(
            re.sub(
                r"(?m)^(    ip_rated_ka: .*\n)",
                lambda m: f"{m[1]}    i_rated_ka: {rating}\n",
                block,
            )
        )
    return head + "\nswitchgear:\n" + "".join(out)


def main() -> None:
    old = LIB.read_text(encoding="utf-8")
    manifest = json.loads((VERSIONS / PREV / "manifest.json").read_text("utf-8"))
    pin = manifest["seeded_from"]["campus_equipment"]
    if hashlib.sha256(old.encode()).hexdigest() != pin["sha256"]:
        raise SystemExit(f"{LIB} is not the library that {PREV} pins")
    new = add_ratings(old)
    LIB.write_text(new, encoding="utf-8")
    shutil.copytree(VERSIONS / PREV, VERSIONS / NEW)
    pin["sha256"] = hashlib.sha256(new.encode()).hexdigest()
    manifest["version"] = NEW
    manifest["seeded_from"].update({"from": PREV, "why": WHY})
    manifest["campus_bay_rated_current"] = {
        "from": PREV,
        "why": WHY,
        "sources": [GE_URL, ABB_URL],
    }
    (VERSIONS / NEW / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
