"""Read one-day template fixtures and adapt their parts to a test network."""

import json
import math
from pathlib import Path

import pandas as pd
import pypsa


def _numbers(value, path=""):
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _numbers(item, f"{path}.{key}" if path else key)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _numbers(item, f"{path}[{index}]")
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        if not math.isfinite(value):
            raise ValueError(f"{path} must be finite")
        yield path


def read(path) -> dict:
    parts = json.loads(Path(path).read_text(encoding="utf-8"))
    buses = {bus["id"] for bus in parts["buses"]}

    for rows, key in (
        ("sources", "p_nom_mw"),
        ("stores", "e_nom_mwh"),
        ("links", "p_nom_mw"),
    ):
        for row in parts[rows]:
            if ("sizable" in row) == (key in row) or row.get(
                "sizable", True
            ) is not True:
                raise ValueError(f"{row['id']}: provide either {key} or sizable=true")
            if key in row and row[key] < 0:
                raise ValueError(f"{row['id']}: {key} must be nonnegative")

    for row in (*parts["loads"], *parts["sources"], *parts["stores"]):
        if row["bus"] not in buses:
            raise ValueError(f"{row['id']}: unknown bus {row['bus']}")
    for link in parts["links"]:
        for end in ("from", "to"):
            if link[end] not in buses:
                raise ValueError(f"{link['id']}: unknown bus {link[end]}")

    for row in (*parts["loads"], *parts["sources"]):
        if "shape" not in row and "peak_mw" not in row:
            continue
        shape = row.get("shape")
        if not isinstance(shape, list) or len(shape) != 24:
            raise ValueError(f"{row['id']}: shape must have 24 hourly shares")
        if any(
            isinstance(share, bool)
            or not isinstance(share, (int, float))
            or not 0 <= share <= 1
            for share in shape
        ):
            raise ValueError(f"{row['id']}: shape shares must be in [0, 1]")

    for load in parts["loads"]:
        if load["kind"] != "truck-charging":
            continue
        count = load.get("charger_count")
        power = load.get("charger_power_mw")
        if (
            type(count) is not int
            or count <= 0
            or isinstance(power, bool)
            or not isinstance(power, (int, float))
            or power <= 0
            or not math.isclose(count * power, load["peak_mw"])
        ):
            raise ValueError(
                f"{load['id']}: peak_mw must equal positive charger_count "
                "times positive charger_power_mw"
            )

    figures = parts["figures"]
    quantities = {key: value for key, value in parts.items() if key != "figures"}
    for key in _numbers(quantities):
        if key not in figures:
            raise ValueError(f"missing figure for {key}")
        entry = figures[key]
        if (
            not {"source", "year", "money_year", "unit", "status"} <= entry.keys()
            or entry["status"] not in {"published", "placeholder"}
            or not entry["source"]
            or not entry["unit"]
        ):
            raise ValueError(f"incomplete figure for {key}")
    return parts


def network(parts: dict) -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=24, freq="h"))
    carriers = {row["carrier"] for row in (*parts["buses"], *parts["sources"])}
    n.add("Carrier", sorted(carriers))
    for bus in parts["buses"]:
        n.add("Bus", bus["id"], carrier=bus["carrier"])
    for row in parts["loads"]:
        n.add(
            "Load",
            row["id"],
            bus=row["bus"],
            p_set=row["peak_mw"] * pd.Series(row["shape"], index=n.snapshots),
        )
    for row in parts["sources"]:
        n.add(
            "Generator",
            row["id"],
            bus=row["bus"],
            carrier=row["carrier"],
            p_nom=row.get("p_nom_mw", 0),
            p_nom_extendable=row.get("sizable", False),
            capital_cost=row["capital_cost_per_mw_year"] / 365,
            marginal_cost=row["marginal_cost_per_mwh"],
            p_max_pu=row.get("shape", 1),
        )

    # The fixture uses a dedicated bus for each store with one charging and
    # one discharging link. The links account for the losses exactly once.
    for store in parts["stores"]:
        (charge,) = (link for link in parts["links"] if link["to"] == store["bus"])
        (discharge,) = (link for link in parts["links"] if link["from"] == store["bus"])
        if not math.isclose(
            charge["efficiency"] * discharge["efficiency"],
            store["efficiency_round_trip"],
        ):
            raise ValueError(
                f"{store['id']}: link efficiencies do not match round trip"
            )
        n.add(
            "Store",
            store["id"],
            bus=store["bus"],
            e_nom=store.get("e_nom_mwh", 0),
            e_nom_extendable=store.get("sizable", False),
            capital_cost=store["capital_cost_per_mwh_year"] / 365,
            e_cyclic=True,
        )
    for link in parts["links"]:
        n.add(
            "Link",
            link["id"],
            bus0=link["from"],
            bus1=link["to"],
            p_nom=link.get("p_nom_mw", 0),
            p_nom_extendable=link.get("sizable", False),
            efficiency=link["efficiency"],
            capital_cost=link["capital_cost_per_mw_year"] / 365,
        )
    return n
