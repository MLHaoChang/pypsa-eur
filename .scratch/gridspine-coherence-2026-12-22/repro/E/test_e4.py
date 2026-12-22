# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""E4: campus run freshness vs the island sidecar, the project's grid code, and the IC's owner assets."""

import json, pytest, yaml
from common import *
from services import (
    campus_electrical_service as ce,
    project_registry,
    grid_code_setting,
)
from tests.test_campus_electrical_service import hub, user_and_db
from tests.test_campus_island_tables import _sidecar
from tests.test_campus_island_hours_run import _island_campus


def test_island(hub):
    _sidecar(hub)
    _island_campus(hub)
    ce.run(hub, {"k": 1, "invest": False})
    run = ce.campus_dir(hub) / "run"
    rd = lambda f: (run / f).read_text() if (run / f).is_file() else None
    before = {
        f: rd(f)
        for f in (
            "campus_island_unit_hourly.csv",
            "campus_island_hourly.csv",
            "island_unit_hourly.csv",
            "island_hourly.csv",
            ce.cs.FREQ_SUMMARY_JSON,
            ce.cs.FREQ_EVENTS_CSV,
        )
    }
    cfg = json.loads(
        (project_registry.project_dir(hub) / "island_config.json").read_text()
    )
    print("[units]", json.dumps(cfg["units"])[:900])
    cfg["units"]["dc_load"]["critical"] = False
    for k in ("bridge_s", "sustained_h"):
        cfg["requirements"][k]["value"] = 0.25 if k == "sustained_h" else 30.0
    out = ce.save_island(hub, cfg)
    print("[island saved] bridge 1 s -> 30 s, load no longer critical")
    st = ce.get_state(hub)
    print(
        "[island] campus stale:",
        st["stale"],
        "grid_code_changed:",
        st["grid_code_changed"],
        "| freq results still served:",
        (run / ce.cs.FREQ_SUMMARY_JSON).is_file(),
    )
    ce.run(hub, {"k": 1, "invest": False})
    after = {f: rd(f) for f in before}
    print(
        "[island] rerun changes:",
        {
            f: (before[f] != after[f])
            for f in before
            if before[f] is not None or after[f] is not None
        },
    )
    a = json.loads(before[ce.cs.FREQ_SUMMARY_JSON])
    b = json.loads(after[ce.cs.FREQ_SUMMARY_JSON])
    print(
        "[diff]",
        {k: (a.get(k), b.get(k)) for k in a if a.get(k) != b.get(k) and k != "ledger"},
    )


def test_grid_code(hub):
    ce.draft(hub)
    a = ce.run(hub, {"k": 1, "profile": "generic_assumed"})
    oa = ce.owner_assets_response(hub)
    print(
        "[code A] assets",
        len(oa["assets"]),
        "stale",
        oa["stale"],
        "unresolved",
        len(oa["unresolved"]),
    )
    print("[profiles]", ce.profiles(hub))
    try:
        r = grid_code_setting.put(hub, "eu_rfg_dcc_ce")
    except AttributeError:
        print("[fns]", [x for x in dir(grid_code_setting) if not x.startswith("_")])
        raise
    st = ce.get_state(hub)
    oa = ce.owner_assets_response(hub)
    print(
        "[code B] state.stale",
        st["stale"],
        "grid_code_changed",
        st["grid_code_changed"],
        "| owner_assets.stale",
        oa["stale"],
        "| psse bundles stale:",
        ce.psse_bundles(hub)["stale"],
    )
    from services import campus_judgment as cj

    b = ce.run(hub, {"k": 1})
    ob = ce.owner_assets_response(hub)
    print(
        "[code B rerun] assets",
        len(ob["assets"]),
        "same:",
        [
            (x.get("name"), x.get("overnight_cost_eur", x.get("capex")))
            for x in ob["assets"]
        ]
        == [
            (x.get("name"), x.get("overnight_cost_eur", x.get("capex")))
            for x in oa["assets"]
        ],
        "hash same",
        oa["source_hash"] == ob["source_hash"],
    )
    print("[A assets]", json.dumps(oa["assets"], default=str)[:600])
    print("[B assets]", json.dumps(ob["assets"], default=str)[:600])
