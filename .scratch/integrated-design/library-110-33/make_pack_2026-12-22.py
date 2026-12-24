# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Add the seven 110/33 kV transformers to the campus library and build defaults pack 2026-12-22 from it.

Integrated design, issue 27, first part. Pack 2026-12-22 = 2026-12-19 byte-equal + three cost rows per unit; its
manifest pins the library's new sha256. Run once from the repository root on the library that 2026-12-19 pins:

    python .scratch/integrated-design/library-110-33/make_pack_2026-12-22.py
"""

import csv
import hashlib
import io
import json
import math
import shutil
from pathlib import Path

NEW, PREV = "2026-12-22", "2026-12-19"
LIB = Path("gridspine/templates/data/campus_assets.yaml")
VERSIONS = Path("pypsa-gui/backend/services/library/defaults_pack/versions")
IEEMA_URL = "https://ieema.org/wp-content/uploads/2020/07/TManual-Chapter-01.pdf"
EI_URL = (
    "https://ei.se/download/18.61d7efeb18b048db98c4e48/1697184391450/"
    "Normv%C3%A4rdeslista-2024-2027.xlsx"
)

#: MVA -> (the 132/33 kV unit with the same cost row, no-load kW, load kW, auxiliary kW, impedance %,
#: Tier 1 and Tier 2 minimum Peak Efficiency Index %, Regulation (EU) No 548/2014 Annex I Table I.7)
UNITS = {
    16.0: (None, 11, 100, 0, 10.0, 99.615, 99.663),
    20.0: ("TR_132_33_20", 12, 110, 0, 10.0, 99.639, 99.684),
    25.0: ("TR_132_33_25", 14, 115, 0, 10.0, 99.657, 99.700),
    31.5: ("TR_132_33_31p5", 18, 125, 0, 12.5, 99.671, 99.712),
    40.0: ("TR_132_33_40", 20, 140, 0, 12.5, 99.684, 99.724),
    50.0: ("TR_132_33_50", 25, 160, 0, 12.5, 99.696, 99.734),
    63.0: ("TR_132_33_63", 27, 190, 4, 12.5, 99.709, 99.745),
}
#: The impedance of the 132/33 kV units, %, by producers/campus.py's class rule.
VK_132_33 = {
    16.0: 8.0,
    20.0: 8.0,
    25.0: 8.0,
    31.5: 10.0,
    40.0: 10.0,
    50.0: 11.0,
    63.0: 11.0,
}
SEK_EUR = 0.10378  # 1 SEK (2022) in EUR (2025), the library's own conversion
CAPEX_16 = (10635175, "R-NR-T-5-1")

SOURCE = """\
#   [IEEMA-SM]  Indian Electrical and Electronics Manufacturers' Association
#               (IEEMA), "Power Transformer - Standardisation Manual", Chapter 1,
#               Annexure 1.1 "Standardised losses for power transformers", p. 11,
#               table "145kV class transformer": impedance, and no-load and
#               full-load loss in the column "Low loss". No edition is printed; the PDF was
#               made on 2014-02-14 and read on 2026-12-22.
#               sha256 a062b1daf6e80de9117767848e3b779deaedb2d6a9a1e571833230193be6552d
#               https://ieema.org/wp-content/uploads/2020/07/TManual-Chapter-01.pdf
#   [EU-548]    Commission Regulation (EU) No 548/2014, Annex I, Table I.7, as
#               amended by Regulation (EU) 2019/1783: minimum Peak Efficiency
#               Index of large liquid-immersed power transformers, Tier 1 (from
#               2015-07-01) and Tier 2 (from 2021-07-01).
"""
PARAGRAPH = """\
# The 110/33 kV units (2026-12-22, integrated design 27) are R10 sizes from 16
# to 63 MVA priced from the [EI-NVL] rows R-NR-T-5-1..6 (123-145/36-52 kV), as
# the 132/33 kV units are. Their impedance and losses are [IEEMA-SM]'s
# standardised values (low loss), unchanged. The table is for the 145 kV class:
# no table for 110 or 123 kV that covers all seven sizes was found (a maker's
# typical 110 kV values start at 31.5 MVA). They stay tagged assumed: a rating
# may not be tagged literature, and the voltage class is not the unit's own. The
# impedance is above that of the 132/33 kV class rule (10 against
# 8 %, 12.5 against 10 or 11 %): the safe side for grid strength, but not for the
# breaking duty of the switchgear behind the transformer. Each unit's Peak
# Efficiency Index, 1 - 2 sqrt(P0 Pk) / Sr, stands in its loss note beside the
# minimum of [EU-548]. A new unit placed on the EU market must meet Tier 2: 16,
# 20, 25 and 31.5 MVA miss it, and 16 and 20 MVA miss Tier 1 too, so an EU
# project buys units with lower losses there than these.
"""


def unit_id(mva):
    return f"TR_110_33_{mva:g}".replace(".", "p")


def field(name, value, source, note):
    return f"    {name}: {{value: {value}, source: {source}, note: {json.dumps(note, ensure_ascii=False)}}}\n"


def pei(mva, p0, pk):
    return 100 * (1 - 2 * math.sqrt(p0 * pk) / (mva * 1000))


def library(text):
    lines = text.splitlines(keepends=True)
    entries, start = {}, None
    for i, line in enumerate(lines):
        if line.startswith("  - id: "):
            start = line[8:].strip()
        if line.startswith("    capex_eur: ") and start:
            entries[start] = line
    out = ""
    for mva, (twin, p0, pk, aux, vk, tier1, tier2) in UNITS.items():
        index = pei(mva, p0, pk)
        misses = (
            "misses Tier 1 and Tier 2"
            if index < tier1
            else "meets Tier 1, misses Tier 2"
            if index < tier2
            else "meets Tier 1 and Tier 2"
        )
        cooling = (
            f"; the {aux} kW of auxiliary (cooling) loss is left out" if aux else ""
        )
        table = f"[IEEMA-SM] p. 11, 145 kV class (not 123 kV), {mva:g} MVA"
        eu = "; new units on the EU market must meet Tier 2" if index < tier2 else ""
        out += f"  - id: {unit_id(mva)}\n"
        klass = "[EI-NVL] R-NR-T-5 voltage class 123-145/36-52 kV"
        out += field("hv_kv", 110.0, "assumed", klass)
        out += field(
            "lv_kv",
            33.0,
            "assumed",
            "33 kV is below the 36-52 kV of [EI-NVL] R-NR-T-5 and is the "
            "nominal voltage of 36 kV equipment",
        )
        out += field(
            "s_mva",
            mva,
            "assumed",
            "R10 size, a row of [IEEMA-SM]'s 145 kV class table",
        )
        out += field(
            "vk_percent",
            vk,
            "assumed",
            f"{table}. Above the {VK_132_33[mva]:g} % of the 132/33 kV class: the safe side for grid strength, not "
            "for switchgear duty",
        )
        out += field(
            "vkr_percent",
            f"{pk / (mva * 1000) * 100:.6g}",
            "assumed",
            f"{table}, low loss: full-load loss {pk} kW / {mva:g} MVA",
        )
        out += field(
            "pfe_kw",
            float(p0),
            "assumed",
            f"{table}, low loss: no-load loss {p0} kW{cooling}. Peak Efficiency Index {index:.3f} %, [EU-548] minimum "
            f"{tier1:.3f} % (Tier 1) and {tier2:.3f} % (Tier 2): {misses}{eu}",
        )
        out += field(
            "i0_percent",
            0.1,
            "assumed",
            "no public source; producers/campus.py class rule",
        )
        if twin:
            out += entries[twin]
        else:
            sek, row = CAPEX_16
            out += field(
                "capex_eur",
                int(round(sek * SEK_EUR, -2)),
                "literature",
                f"[EI-NVL] {row}, 123-145/36-52 kV 16 MVA, {sek} SEK (2022) -> EUR 2025",
            )
        i = next(k for k, line in enumerate(lines) if line == "  - id: TR_132_33_100\n")
        out += "".join(
            line
            for line in lines[i : i + 12]
            if line.startswith(("    opex_frac", "    lifetime_a"))
        )
    at = text.index("  - id: TR_110_20_16\n")
    text = text[:at] + out + text[at:]
    at = text.index("#\n# Conversion. Money is EUR")
    text = text[:at] + SOURCE + text[at:]
    at = text.index("#\n# The discount rate is unchanged")
    text = text[:at] + "#\n" + PARAGRAPH + text[at:]
    a = "# impedances and losses are unchanged from the shipped library, except the\n# 220/110 kV units' losses (see below), and stay `assumed` (only a cost may be\n# tagged `literature`).\n"
    assert text.count(a) == 1
    return text.replace(
        a,
        "# impedances and losses are unchanged from the shipped library, except the\n"
        "# 220/110 kV units' losses and the 110/33 kV units (see below), and stay\n"
        "# `assumed` (only a cost may be tagged `literature`).\n",
    )


def rows(lib_entries, model):
    """The three pack rows of each unit, shaped as the 132/33 kV 100 MVA unit's."""
    out = []
    for mva, (twin, *_rest) in UNITS.items():
        uid = unit_id(mva)
        for r in model["TR_132_33_100"]:
            r = {
                k: v.replace("TR_132_33_100", uid).replace("tr_132_33_100", uid.lower())
                for k, v in r.items()
            }
            if r["parameter"] == "overnight":
                e = lib_entries[uid]["capex_eur"]
                r["original_value"], r["note"] = str(float(e["value"])), e["note"]
                r["source"] = (
                    model[twin][0]["source"]
                    if twin
                    else model["TR_132_33_40"][0]["source"].replace(
                        "R-NR-T-5-5", CAPEX_16[1]
                    )
                )
            out.append(r)
    return out


def main():
    import yaml

    old = json.loads((VERSIONS / PREV / "manifest.json").read_text(encoding="utf-8"))
    pin = old["seeded_from"]["campus_equipment"]["sha256"]
    assert hashlib.sha256(LIB.read_bytes()).hexdigest() == pin, (
        "run on the library 2026-12-19 pins"
    )
    text = library(LIB.read_text(encoding="utf-8"))
    LIB.write_text(text, encoding="utf-8", newline="\n")
    entries = {e["id"]: e for e in yaml.safe_load(text)["transformers"]}

    shutil.copytree(VERSIONS / PREV, VERSIONS / NEW)
    csv_path = VERSIONS / NEW / "values.csv"
    body = csv_path.read_bytes().decode("utf-8")
    model = {}
    reader = csv.DictReader(io.StringIO(body))
    for r in reader:
        model.setdefault(r["source_technology"], []).append(r)
    buf = io.StringIO()
    new = rows(entries, model)
    csv.DictWriter(buf, reader.fieldnames, lineterminator="\n").writerows(new)
    at = body.index("transformer.tr_110_20_16.investment.overnight,")
    csv_path.write_bytes((body[:at] + buf.getvalue() + body[at:]).encode("utf-8"))

    man = old
    man["version"] = NEW
    seed = man["seeded_from"]
    why = (
        "integrated design 27: the campus library gains seven 110/33 kV transformers, "
        "TR_110_33_16/20/25/31p5/40/50/63"
    )
    seed["from"], seed["why"] = PREV, f"{why}; every {PREV} row is unchanged"
    seed["campus_equipment"]["sha256"] = hashlib.sha256(LIB.read_bytes()).hexdigest()
    seed["campus_equipment"]["entries"] += len(UNITS)
    man["campus_110_33_transformers"] = {
        "from": PREV,
        "why": f"{why}, priced from Ei Normvärdeslista rows R-NR-T-5-1..6 (123-145/36-52 kV) as the 132/33 kV units, "
        "with impedance and losses from IEEMA's standardised low-loss table for the 145 kV class (tagged assumed); "
        f"every {PREV} row, the finance defaults, tariffs and load profiles are unchanged",
        "rows": [r["key"] for r in new],
        "source": EI_URL,
        "losses_source": IEEMA_URL,
    }
    (VERSIONS / NEW / "manifest.json").write_text(
        json.dumps(
            man, indent=2, ensure_ascii=json_ascii(VERSIONS / PREV / "manifest.json")
        )
        + "\n",
        encoding="utf-8",
    )


def json_ascii(path):
    """Whether the previous manifest escapes non-ASCII text, so that the diff stays small."""
    return path.read_text(encoding="utf-8").isascii()


if __name__ == "__main__":
    main()
