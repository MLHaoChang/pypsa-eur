# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The one-year microgrid with 5 new batteries and every size fixed (integrated design issue 49): the loss of 11.35 MW
of PV at hour 110 settled 1.07 Hz off, against a limit of 1 Hz. The plan now keeps it in range at no cost."""

from __future__ import annotations

import json
import queue
import threading

import pandas as pd
import pytest

from tests.test_campus_island_cuts_e2e import user_and_db  # noqa: F401
from tests.test_eh_staged_hubs import T, _open
from tests.test_microgrid_gfm_demo import _frequency_check

SPARE = "diesel_new"  # the template lets the plan buy it, and the plan does not


@pytest.mark.live_solve
@pytest.mark.slow
def test_the_plan_of_fixed_sizes_fails_no_frequency_check(
    user_and_db,  # noqa: F811
    reset_backend,
    monkeypatch,
    tmp_path,
):  # noqa: F811
    from services import campus_electrical_service as ce
    from services import project_registry
    from services.pypsa_service import PyPSAService
    from services.solver import solve_rules
    from services.solver_service import run_simulation

    def without_the_spare(folder):
        path = folder / "island_config.json"
        settings = json.loads(path.read_text())
        settings["units"].pop(SPARE)
        path.write_text(json.dumps(settings))

    n, cfg = _open("eh_microgrid", monkeypatch, tmp_path)
    for table in (
        n.generators,
        n.links,
        n.lines,
        n.transformers,
        n.stores,
        n.storage_units,
    ):
        for name in ("p_nom_extendable", "s_nom_extendable", "e_nom_extendable"):
            if name in table:
                table[name] = False
    n.storage_units.loc["bess_new", "p_nom"] = 5.0
    n.remove("Generator", SPARE)
    without_the_spare(tmp_path)
    status, _ = run_simulation(
        cfg,
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **_: None,
    )
    assert status == "ok"
    # 3,357,586.69 EUR a year without the rows that hold the settled frequency.
    assert n.objective == pytest.approx(3_357_586.69, abs=20_000.0)
    solve_rules.record(n, cfg)

    db, user = user_and_db
    row = project_registry.create_root(db, user, "Five batteries")
    folder = project_registry.ensure_project_dir(row)
    n.export_to_netcdf(str(folder / "network.nc"))
    T.write_sidecars(folder, "eh_microgrid")
    without_the_spare(folder)
    ce.draft(row)
    run = _frequency_check(row)
    events = pd.read_csv(run / "campus_freq_events.csv")
    assert (
        json.loads((run / "campus_freq_summary.json").read_text())["failing_hours"]
        == []
    )
    lost = events[events["event"].isin(["E2", "E3", "E5"]) & events["i_max_pu"].isna()]
    assert (
        set(lost["event"]) == {"E2", "E3", "E5"}
        and lost["hour"].nunique() == 168
        and lost["ok"].notna().all()
    )
    assert lost["df_qss_hz"].abs().max() == pytest.approx(0.996, abs=0.004)
