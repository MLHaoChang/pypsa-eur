# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Give the gas genset the values of a gas engine and build defaults pack 2026-12-25 (E5-31).

Until 2026-12-24 ``gas-genset`` carried the open-cycle gas turbine's values, which ``scgt`` carries too. Pack
2026-12-25 = 2026-12-24 byte-equal except the four ``gas-genset`` rows and a fifth one, the variable O&M. Run once from the repository root:

    python .scratch/engine-prices/make_pack_2026-12-25.py
"""

import csv
import io
import json
import shutil
from pathlib import Path

NEW, PREV = "2026-12-25", "2026-12-24"
VERSIONS = Path("pypsa-gui/backend/services/library/defaults_pack/versions")
URL = "https://ens.dk/media/6571/download"
SHEET = (
    "Danish Energy Agency, Technology Data for Generation of Electricity and District Heating, version 0017 "
    "(May 2025), sheet '51 Natural Gas Engine Plant'"
)
#: technology-data v0.14.0's factor from the sheet's 2015 EUR to 2025 EUR.
FACTOR = 1469.3834 / 1100
#: The sheet's 2030 column: EUR/kW and EUR/MW a year, both 2015 EUR; note L's observed range of the investment.
OVERNIGHT, LOW, HIGH, FOM = 474, 443, 616, 6250
#: EUR/MWh of electricity, 2015 EUR.
VOM = 6
SCOPE = (
    "a plant of 20 engines of 10 MW; with buildings, installation and the connections inside the plant, without "
    "strengthening of the grid, contingency and the owner's own costs"
)
#: The catalogue's guideline, page 14 (finance gatekeeper).
INSIDE = (
    "the engine's own switchgear bay counts among those connections (guideline of the catalogue, p. 14), the "
    "connection to the public grid outside the plant does not"
)
ROWS = {
    "overnight": {
        "label": "Gas genset (gas engine plant) overnight cost",
        "original_value": round(OVERNIGHT * FACTOR, 4),
        "range_low": round(LOW * FACTOR, 4),
        "range_high": round(HIGH * FACTOR, 4),
        "source": f"{SHEET}, row 'Specific investment', 2030",
        "note": f"{OVERNIGHT} EUR/kW in the sheet's 2015 EUR x {FACTOR:.6f} (technology-data v0.14.0) -> 2025 EUR; "
        f"range: note L, {LOW} to {HIGH} EUR/kW observed; {SCOPE}; {INSIDE}",
    },
    "fom_share": {
        "label": "Gas genset (gas engine plant) fixed O&M (share of overnight cost per year)",
        "original_value": round(FOM / OVERNIGHT / 10, 4),
        "range_low": round(0.7 * FOM / OVERNIGHT / 10, 4),
        "range_high": round(1.3 * FOM / OVERNIGHT / 10, 4),
        "range_source": "assumed",
        "source": f"{SHEET}, row 'Fixed O&M', 2030",
        "note": f"{FOM} EUR/MW a year / {OVERNIGHT} EUR/kW, both in 2015 EUR; for a plant with few running hours",
    },
    "lifetime": {
        "label": "Gas genset (gas engine plant) lifetime",
        "original_value": 25.0,
        "range_low": 17.5,
        "range_high": 32.5,
        "range_source": "assumed",
        "source": f"{SHEET}, row 'Technical lifetime', 2030",
    },
    "efficiency": {
        "label": "Gas genset (gas engine plant) efficiency (electricity, annual average)",
        "original_value": 0.48,
        "range_low": 0.46,
        "range_high": 0.5,
        "source": f"{SHEET}, row 'Electricity efficiency, net, annual average', 2030",
        "note": "range: the annual average of 2020 and the name plate of 2030 on the same sheet",
    },
}
VARIABLE = {
    "parameter": "vom",
    "label": "Gas genset (gas engine plant) variable O&M",
    "original_value": round(VOM * FACTOR, 4),
    "original_unit": "EUR/MWh",
    "unit": "EUR/MWh",
    "range_low": round(0.7 * VOM * FACTOR, 4),
    "range_high": round(1.3 * VOM * FACTOR, 4),
    "range_source": "assumed",
    "source": f"{SHEET}, row 'Variable O&M', 2030",
    "note": f"{VOM} EUR/MWh of electricity in the sheet's 2015 EUR x {FACTOR:.6f} (technology-data v0.14.0) -> 2025 EUR",
}


def write(row, header):
    buf = io.StringIO()
    csv.DictWriter(buf, header, lineterminator="").writerow(row)
    return buf.getvalue()


def values(body):
    lines = body.split("\n")
    header = next(csv.reader([lines[0]]))
    for parameter, new in ROWS.items():
        key = f"gas-genset.investment.{parameter}"
        (i,) = [k for k, line in enumerate(lines) if line.startswith(key + ",")]
        row = dict(zip(header, next(csv.reader([lines[i]]))))
        row |= {
            "source_technology": "gas engine plant",
            "range_source": "source",
            "source_year": "2025",
            "source_url": URL,
        } | {k: str(v) for k, v in new.items()}
        lines[i] = write(row, header)
        if parameter == "overnight":
            money = row
    # After the last of the four: the variable O&M, money like the overnight cost.
    variable = money | {k: str(v) for k, v in VARIABLE.items()}
    lines.insert(i + 1, write(variable | {"key": "gas-genset.investment.vom"}, header))
    return "\n".join(lines)


def main():
    previous = VERSIONS / PREV / "manifest.json"
    man = json.loads(previous.read_text(encoding="utf-8"))
    shutil.copytree(VERSIONS / PREV, VERSIONS / NEW)
    path = VERSIONS / NEW / "values.csv"
    path.write_bytes(values(path.read_bytes().decode("utf-8")).encode("utf-8"))
    why = "E5-31: the gas genset takes the values of a gas engine plant (sheet 51), not of the gas turbine (sheet 52)"
    man["version"] = NEW
    man["seeded_from"]["from"] = PREV
    man["seeded_from"]["why"] = (
        f"{why}, and gets its variable O&M; every other {PREV} row is unchanged"
    )
    man["gas_engine"] = {
        "from": PREV,
        "why": f"{why}; the turbine keeps its own rows (scgt); every other {PREV} row, the finance defaults, tariffs "
        "and load profiles are unchanged",
        "rows": [f"gas-genset.investment.{p}" for p in (*ROWS, "vom")],
        "source": URL,
    }
    (VERSIONS / NEW / "manifest.json").write_text(
        json.dumps(
            man,
            indent=2,
            ensure_ascii=previous.read_text(encoding="utf-8").isascii(),
        )
        + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
