# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8, frequency-cuts loop: a hub whose UPS-bridged start (E4) fails, next to failures a cut can fix.
Copy to pypsa-gui/backend/tests/test_zz_e8_cuts.py; E8_B2 = MW of a second, fixed battery, E8_ROCOF = limit in Hz/s,
E8_BLOCKS = pickup blocks in MW, E8_G = genset MW, E8_FMIN = Hz, E8_OUT = result file."""
import json
import os

import pandas as pd
import pypsa  # noqa: F401
from services import campus_electrical_service as ce
from services import campus_island_cuts as cic
from services import project_registry
from tests import test_campus_island_cuts_e2e as e2e
from tests.test_island_rows import _BESS, _a

user_and_db = e2e.user_and_db
B2, ROCOF = float(os.environ.get("E8_B2", 15)), float(os.environ.get("E8_ROCOF", 1))
FMIN = float(os.environ.get("E8_FMIN", 47.5))
GENSET = float(os.environ.get("E8_G", 15))
BLOCKS = [float(b) for b in os.environ.get("E8_BLOCKS", "20").split(",")]


def _net():
    n = e2e._network()
    n.generators.loc["g", "p_nom"] = GENSET
    if B2:
        n.add("StorageUnit", "bess2", bus="mv", carrier="battery", p_nom=B2, max_hours=2.0,
              cyclic_state_of_charge=True)
        n.optimize(solver_name="highs")
    return n


def _side():
    s = e2e._sidecar()
    if B2:
        s["units"]["bess2"] = dict(_BESS)
    r = s["requirements"]
    r["scenarios"], r["pickup_blocks"] = ["seamless", "ups_bridged"], _a(BLOCKS)
    for part in r["frequency_limits"].values():
        part["rocof_hz_per_s"], part["f_min_hz"] = _a(ROCOF), _a(FMIN)
    return s


def _tables(row):
    run = ce.campus_dir(row) / "run"
    ev = pd.read_csv(run / "campus_freq_events.csv")
    cols = [c for c in ("hour", "scenario", "event", "block", "dp_mw", "ok", "binding") if c in ev]
    return {"events": ev[cols].to_dict("records"), "proposed": [
        {k: r[k] for k in ("hour", "event", "kind", "required", "applicable")} for r in cic._proposed_rows(row)],
        "losses": pd.read_csv(run / "campus_freq_losses.csv").to_dict("records")
        if (run / "campus_freq_losses.csv").is_file() else sorted(p.name for p in run.glob("campus_*"))}


def test_case(user_and_db):  # noqa: F811
    db, user = user_and_db
    row = project_registry.create_root(db, user, "E8 cuts")
    d = project_registry.ensure_project_dir(row)
    _net().export_to_netcdf(str(d / "network.nc"))
    (d / "island_config.json").write_text(json.dumps(_side()))
    ce.draft(row)
    ce.run(row, e2e.SETTINGS)
    out = {"before": _tables(row)}
    try:
        r = e2e._loop(row, rerun=lambda p: cic._rerun(p, e2e.SETTINGS))
        out["loop"] = {"stopped": r["stopped"], "verdicts": [t["verdict"] for t in r["trials"]]}
    except Exception as exc:  # noqa: BLE001
        out["loop"] = repr(getattr(exc, "detail", exc))
    out["after"] = _tables(row)
    from services.campus_island_report import island_report
    rep = island_report(row)
    out["report"] = [t for t in rep.get("tables", []) if "freq" in str(t.get("id", ""))] or list(rep)
    out["cuts_file"] = json.loads((d / "island_cuts.json").read_text()) if (d / "island_cuts.json").is_file() else None
    open(os.environ["E8_OUT"], "w").write(json.dumps(out, indent=1, default=str))
