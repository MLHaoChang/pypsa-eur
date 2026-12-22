# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The app's campus draft shows what it left out and the balance it could not
close (GridSpine coherence review 2026-12-22, issue 12, slice 1).
"""

import pandas as pd

from services import campus_electrical_service as ce
from services import project_registry
from tests.test_campus_electrical_service import hub_network, user_and_db  # noqa: F401


def _draft(user_and_db, n):  # noqa: F811
    db, user = user_and_db
    row = project_registry.create_root(db, user, "Campus Hub")
    path = project_registry.ensure_project_dir(row) / "network.nc"
    n.export_to_netcdf(str(path))
    return row, ce.draft(row)


def test_the_draft_lists_a_switched_off_genset_and_an_undrafted_store(user_and_db):  # noqa: F811
    n = hub_network()
    n.add("Generator", "spare", bus="mv", carrier="gas", p_nom=30.0, active=False)
    n.add("Store", "cell", bus="mv", e_nom=50.0)
    power = pd.Series(0.0, n.snapshots)
    power.iloc[3] = 12.0
    n.stores_t.p = power.to_frame("cell")
    n.links_t.p1["grid_import"] += power
    n.links_t.p0["grid_import"] -= power
    row, drafted = _draft(user_and_db, n)
    assert "SPARE" not in drafted["campus_yaml"] and "spare: switched off" in " ".join(
        drafted["skipped"]
    )
    assert any(
        s.startswith("store cell: on bus mv, not drafted") for s in drafted["skipped"]
    )
    (gap,) = [s for s in drafted["skipped"] if s.startswith("hourly balance")]
    assert "-12.0 MW in period 2030, hour 3" in gap
    notes = (ce.campus_dir(row) / ce.NOTES_FILE).read_text()
    assert "hourly balance" in notes


def test_a_solved_hub_that_balances_has_no_balance_line(user_and_db):  # noqa: F811
    _, drafted = _draft(user_and_db, hub_network())
    assert not [s for s in drafted["skipped"] if "balance" in s]


def test_text_in_a_branch_flow_or_a_units_power_still_drafts(user_and_db):  # noqa: F811
    n = hub_network()
    n.links_t.p1["grid_import"] = "many"
    n.generators_t.p = n.generators_t.p.astype(str) + " MW"
    row, drafted = _draft(user_and_db, n)
    (line,) = [s for s in drafted["skipped"] if "balance" in s]
    assert "not checked" in line
    assert ce.draft(row, overwrite=True)["skipped"] == drafted["skipped"]
