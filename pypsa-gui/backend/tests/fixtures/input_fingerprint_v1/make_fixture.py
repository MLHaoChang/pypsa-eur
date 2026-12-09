"""Wrote this folder once, on master 3a7de539, before the recipe list existed (FP-OLD-1).

The folder is immutable (MASTER-FIXTURE-IMMUTABLE-1): never re-run this script or edit its outputs. A
recipe change that moves these digests must add a new recipe, never touch v1.

The project carries what later recipes treat differently: a finance block (finance-2 05) and user time
series that are an exact copy of the network's own column, a one-value edit of one, and a longer-than-window
profile (dc 17)."""

import json
from pathlib import Path

import pandas as pd
import pypsa

from services.workflow_tools import _network_input_fingerprint

HERE = Path(__file__).resolve().parent


def build():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=6, freq="h"))
    n.add("Carrier", ["AC", "solar", "gas"])
    n.add("Bus", "b0", carrier="AC")
    n.add(
        "Generator",
        "pv",
        bus="b0",
        carrier="solar",
        p_nom=10.0,
        marginal_cost=0.0,
        p_max_pu=[0.0, 0.1, 0.5, 0.9, 0.4, 0.0],
    )
    n.add("Generator", "gt", bus="b0", carrier="gas", p_nom=20.0, marginal_cost=55.5)
    n.add("Load", "site", bus="b0", p_set=[4.0, 4.5, 5.0, 5.5, 5.0, 4.0])
    config = {
        "solver_name": "highs",
        "goal": {"kind": "least_cost"},
        "finance": {
            "currency": "EUR",
            "discount_rate": 0.07,
            "tariff_eur_per_mwh": 61.0,
        },
    }
    long_index = pd.date_range("2030-01-01", periods=8, freq="h")
    user_ts = {
        ("generators", "p_max_pu", "pv"): n.generators_t.p_max_pu["pv"].copy(),
        ("loads", "p_set", "site"): n.loads_t.p_set["site"]
        .copy()
        .where(lambda s: s.index != s.index[2], 5.25),
        ("generators", "p_max_pu", "gt"): pd.Series(
            [1.0] * 8, index=long_index, name="gt"
        ),
    }
    return n, config, user_ts


def load():
    """The stored project as a fingerprint context: `(network, config, user_ts)` read back from the files."""
    n = pypsa.Network(str(HERE / "network.nc"))
    config = json.loads((HERE / "config.json").read_text())
    user_ts = {
        tuple(e["key"]): pd.Series(
            e["values"], index=pd.DatetimeIndex(e["index"]), name=e["key"][2]
        )
        for e in json.loads((HERE / "user_ts.json").read_text())
    }
    return n, config, user_ts


def digests():
    """v1's `(plain, exact)` digests of the stored project, as master wrote them."""
    import types

    n, config, user_ts = load()
    ctx = types.SimpleNamespace(
        network=n,
        solver_state={"solver_config": config},
        user_ts=user_ts,
        storage_dir=None,
    )
    return _network_input_fingerprint(ctx), _network_input_fingerprint(ctx, exact=True)


def main():
    n, config, user_ts = build()
    n.export_to_netcdf(HERE / "network.nc")
    (HERE / "config.json").write_text(
        json.dumps(config, indent=1, sort_keys=True) + "\n"
    )
    (HERE / "user_ts.json").write_text(
        json.dumps(
            [
                {
                    "key": list(k),
                    "index": [t.isoformat() for t in s.index],
                    "values": s.tolist(),
                }
                for k, s in user_ts.items()
            ],
            indent=1,
        )
        + "\n"
    )
    plain, exact = digests()
    (HERE / "digests.json").write_text(
        json.dumps({"plain": plain, "exact": exact}, indent=1) + "\n"
    )


if __name__ == "__main__":
    main()
