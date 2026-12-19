"""
Build the LG-14 ComStock library shapes from one published aggregate file.

Usage (repo root):  python3 -I .scratch/library-gap-implementation/lg14/extract_comstock.py RAW.csv OUT_DIR

RAW.csv is the one file named in SOURCE.md; its sha256 is checked before use. OUT_DIR gets
`comstock_ma_office_<part>.csv` (month x daytype x hour factors, the layout of the synthetic
library shapes), `comstock_ma_office.json` (provenance sidecar) and the cell fixture the tests
check against. Never run on any other file.
"""

import csv
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

RAW_SHA256 = "2091bcc35fae6513e1560bef5283fcdde6b365b94fe54ea147978e43a7d0b7a8"
RELEASE = "2025/comstock_amy2018_release_3"
SOURCE_KEY = (
    "nrel-pds-building-stock/end-use-load-profiles-for-us-building-stock/"
    + RELEASE
    + "/timeseries_aggregates/by_state/upgrade=0/state=MA/up0-ma-mediumoffice.csv"
)
EL = "out.electricity.{}.energy_consumption.kwh"
GAS_TOTAL = "out.natural_gas.total.energy_consumption.kwh"
END_USES = [
    "cooling",
    "exterior_lighting",
    "fans",
    "heat_recovery",
    "heat_rejection",
    "heating",
    "interior_equipment",
    "interior_lighting",
    "pumps",
    "pv",
    "refrigeration",
    "water_systems",
]
FIXTURE_CELLS = [(1, "weekday", 10), (7, "weekend", 3), (12, "weekday", 23)]


def cells(s: pd.Series) -> pd.DataFrame:
    """
    Mean power (kW) per (month, daytype, hour). Stamps are period ENDING: 00:15 is the first
    quarter hour of 2018-01-01 and the last stamp, 2019-01-01 00:00, closes 2018-12-31 23:xx.
    """
    start = s.index - pd.Timedelta(minutes=15)
    kw = pd.Series(s.to_numpy() * 4.0, index=start)
    daytype = np.where(kw.index.dayofweek < 5, "weekday", "weekend")
    g = kw.groupby([kw.index.month, daytype, kw.index.hour]).mean()
    g.index.names = ["month", "daytype", "hour"]
    return g


def write(path: Path, g: pd.Series, divisor: float) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["month", "daytype", "hour", "factor"])
        for m in range(1, 13):
            for d in ("weekday", "weekend"):
                for h in range(24):
                    w.writerow([m, d, h, f"{g[(m, d, h)] / divisor:.6f}"])


def main(raw: Path, out: Path) -> None:
    blob = raw.read_bytes()
    if hashlib.sha256(blob).hexdigest() != RAW_SHA256:
        raise SystemExit("raw file is not the pinned release file")
    df = pd.read_csv(raw, parse_dates=["timestamp"]).set_index("timestamp")
    if (
        len(df) != 35040
        or df.index[0] != pd.Timestamp("2018-01-01 00:15")
        or df.index[-1] != pd.Timestamp("2019-01-01 00:00")
        or not (df.index.to_series().diff().dropna() == pd.Timedelta(minutes=15)).all()
    ):
        raise SystemExit("not one complete 2018 year of 15-minute period-ending stamps")
    total = df[EL.format("total")]
    if (
        df[[EL.format(u) for u in END_USES]].sum(axis=1) - total
    ).abs().max() > 0.5:  # source rounding: <= 0.084 kWh seen on rows of ~84,000 kWh
        raise SystemExit("electricity end uses do not sum to the file's total")
    series = {
        "electricity": total,
        "cooling": df[EL.format("cooling")],
        "heating": df[EL.format("heating")],
        "gas": df[GAS_TOTAL],
    }
    series["other"] = total - series["cooling"] - series["heating"]
    tables = {k: cells(v) for k, v in series.items()}
    el_peak = float(tables["electricity"].max())
    gas_peak = float(tables["gas"].max())
    out.mkdir(parents=True, exist_ok=True)
    for k, g in tables.items():
        write(
            out / f"comstock_ma_office_{k}.csv", g, gas_peak if k == "gas" else el_peak
        )
    annual_mwh = {k: float(v.sum() / 1000.0) for k, v in series.items()}
    meta = {
        "source_key": SOURCE_KEY,
        "release": RELEASE,
        "raw_sha256": RAW_SHA256,
        "models_used": int(df["models_used"].iloc[0]),
        "floor_area_represented_sqft_per_year": float(
            df["floor_area_represented"].iloc[0]
        ),
        "source_annual_mwh": annual_mwh,
        "annual_share_of_electricity": {
            k: annual_mwh[k] / annual_mwh["electricity"]
            for k in ("electricity", "cooling", "heating", "other")
        },
        "peak_kw_state_aggregate": {"electricity": el_peak, "gas": gas_peak},
    }
    (out / "extract_meta.json").write_text(
        json.dumps(meta, indent=1, sort_keys=True) + "\n"
    )
    # Cell fixture: the raw quarter-hour kWh values behind three cells, with their column.
    rows = []
    start = df.index - pd.Timedelta(minutes=15)
    for m, d, h in FIXTURE_CELLS:
        dt = np.where(start.dayofweek < 5, "weekday", "weekend")
        sel = (start.month == m) & (dt == d) & (start.hour == h)
        for ts, row in df[sel].iterrows():
            rows.append(
                [
                    m,
                    d,
                    h,
                    ts.isoformat(sep=" "),
                    row[EL.format("total")],
                    row[EL.format("cooling")],
                    row[EL.format("heating")],
                    row[GAS_TOTAL],
                ]
            )
    with (out / "comstock_ma_office_cells.csv").open(
        "w", encoding="utf-8", newline=""
    ) as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(
            [
                "month",
                "daytype",
                "hour",
                "stamp_period_end",
                "electricity_kwh",
                "cooling_kwh",
                "heating_kwh",
                "gas_kwh",
            ]
        )
        w.writerows(rows)
    print(json.dumps(meta, indent=1, sort_keys=True))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
