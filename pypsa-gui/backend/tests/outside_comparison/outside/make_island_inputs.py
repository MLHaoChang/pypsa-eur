# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Write ``published/island_inputs.csv.gz``: a year of hours for the island case.

Run once, not by the tests::

    python -I make_island_inputs.py <Microgrids.py>/examples/data/Ouessant_data_2016.csv \
        ../published/island_inputs.csv.gz [--measured-load]

PV (per kW installed) is the file's PVGIS column; wind output (per kW) is the
notebook's power curve on its PVGIS wind speed times 1.059. The load is a
made-up one with the measured year's peak, lowest hour and energy (three totals)
and none of its hourly values: its shape is this script's own formula. ``--measured-load`` keeps the file's own load, for a local run that is
not stored.
"""

import csv
import gzip
import math
import sys

PEAK_KW, LOWEST_KW, YEAR_MWH = 1707.0, 294.0, 6775.0


def wind_pu(speed: float) -> float:
    """Microgrids.py ``WindPower.capacity_from_wind``, for the notebook's 900 kW turbine."""
    cp, alpha, cut_out = 0.521, 3.1, 25.0
    tsp = 900e3 / (math.pi * 26.0**2)  # W per m2 of swept area
    if speed > cut_out:
        return 0.0
    raw = 0.5 * cp * 1.225 / tsp * speed**3
    return max(0.0, -math.log(math.exp(-alpha) + math.exp(-alpha * raw)) / alpha)


def made_up_load() -> list[float]:
    """A winter-peaking year with a morning and an evening peak, with the three totals above."""
    shape = []
    for h in range(8760):
        day, hour = divmod(h, 24)
        season = math.cos(2 * math.pi * (day - 15) / 365)
        daily = 0.6 * math.exp(-(((hour - 9) / 3.0) ** 2)) + math.exp(
            -(((hour - 19) / 2.5) ** 2)
        )
        weather = math.sin(2 * math.pi * day / 9.7) * math.sin(2 * math.pi * day / 31)
        shape.append(1.0 + 0.45 * season + 0.5 * daily + 0.12 * weather)
    # bend the shape between the lowest and the peak load until the year's energy fits
    low, top = min(shape), max(shape)
    unit = [(s - low) / (top - low) for s in shape]

    def year(k):
        return [LOWEST_KW + (PEAK_KW - LOWEST_KW) * u**k for u in unit]

    lo, hi = 0.1, 10.0  # the energy falls as k grows
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if sum(year(mid)) > YEAR_MWH * 1000 else (lo, mid)
    return year(lo)


def main(source: str, out: str, measured: bool) -> None:
    with open(source, encoding="utf-8") as fh:
        rows = list(csv.reader(fh))[2:]
    assert len(rows) == 8760
    load = [float(r[1]) for r in rows] if measured else made_up_load()
    with open(out, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz:
        gz.write(b"load_mw,pv_pu,wind_pu\n")
        for r, kw in zip(rows, load):
            pv, speed = float(r[2]) / 1000, float(r[4]) * 1.059
            gz.write(f"{kw / 1000:.6f},{pv:.6f},{wind_pu(speed):.6f}\n".encode())
    print(
        f"peak {max(load):.1f} kW, lowest {min(load):.1f} kW, {sum(load) / 1000:.1f} MWh"
    )


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], "--measured-load" in sys.argv[3:])
