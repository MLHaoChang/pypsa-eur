# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The backup proof tries a window in every investment period, not only the largest one."""

from __future__ import annotations

import re
from pathlib import Path
import numpy as np
import pandas as pd
import pytest

from services.adequacy import dc_backup
from tests.test_dc_backup import _dc, _run
from tests.test_dc_backup_spare_genset import _site


def _two_periods():
    """2030: 10 MW of load and one 10 MW genset. 2040: 20 MW and three."""
    n, island = _site([10.0, 10.0, 10.0])
    n.set_snapshots(
        pd.MultiIndex.from_product([[2030, 2040], n.snapshots], names=["period", "t"])
    )
    n.investment_periods = [2030, 2040]
    n.generators.loc[["g2", "g3"], "build_year"] = 2040
    n.loads_t.p_set["crit"] = np.repeat([10.0, 20.0], 24)
    return n, island


@pytest.mark.live_solve
def test_a_period_with_less_load_and_fewer_gensets_is_proved_too():
    from project_templates import eh_templates as t

    n, island = _two_periods()
    spec = _dc("genset")
    assert spec.redundancy == "N+1"
    out = dc_backup.assess(
        n,
        island,
        spec,
        years=10,
        prices=dc_backup.pack_prices(t.TEMPLATE_PACK_VERSION),
        **_run(),
    )
    assert out["verdict"] == "fail"
    assert out["proofs"]["genset"]["period"] == 2030
    assert out["window"]["period"] == 2030
    assert out["window"]["first"].startswith("2030-01-01")
    assert [
        (w["period"], w["verdict"]) for w in out["proofs"]["genset"]["other_windows"]
    ] == [(2040, "pass")]


def test_the_window_with_most_energy_above_what_runs_is_tried_as_well():
    """4 h, 10 MW in service: flat 9 MW holds more energy, 12, 5, 5, 5 MW needs more than the gensets give."""
    load = np.array([9.0] * 4 + [0.0] * 4 + [12.0, 5.0, 5.0, 5.0])
    windows = dc_backup.period_windows(
        load, np.ones(load.size), 4.0, np.zeros(load.size), {0: 10.0}
    )
    assert [w["start"] for w in windows] == [0, 8]


@pytest.mark.live_solve
def test_a_period_too_short_for_the_outage_is_named_and_blocks_a_pass():
    from project_templates import eh_templates as t

    n, island = _two_periods()
    # 2030 models 3 hours, under the 4 h outage: its failing site is never tried.
    n.snapshot_weightings.loc[2030, :] = 3.0 / 24.0
    out = dc_backup.assess(
        n,
        island,
        _dc("genset"),
        years=10,
        prices=dc_backup.pack_prices(t.TEMPLATE_PACK_VERSION),
        **_run(),
    )
    proof = out["proofs"]["genset"]
    note = (
        "Not tried: period 2030, because it has fewer modelled hours than the outage."
    )
    assert proof["not_tried_note"] == note
    assert (proof["verdict"], proof["reason"]) == ("not_shown", note)
    assert out["verdict"] == "not_shown"


@pytest.mark.live_solve
def test_a_period_without_critical_load_is_named_not_passed(monkeypatch):
    from project_templates import eh_templates as t
    from services.adequacy import dtc

    solves, real = [], dtc.run_dtc_stress
    monkeypatch.setattr(
        dtc, "run_dtc_stress", lambda *a, **k: solves.append(1) or real(*a, **k)
    )

    n, island = _two_periods()
    for load in dc_backup.critical_loads(island):
        n.loads.loc[load, "p_set"] = 0.0
        if load in n.loads_t.p_set.columns:
            n.loads_t.p_set.loc[2030, load] = 0.0
        else:
            n.loads_t.p_set[load] = [0.0 if p == 2030 else 8.0 for p, _ in n.snapshots]
    out = dc_backup.assess(
        n,
        island,
        _dc("genset"),
        years=10,
        prices=dc_backup.pack_prices(t.TEMPLATE_PACK_VERSION),
        **_run(),
    )
    proof = out["proofs"]["genset"]
    assert proof["period"] == 2040
    assert [(o["period"], o["no_critical_load"]) for o in proof["other_windows"]] == [
        (2030, True)
    ]
    assert len(solves) == 1  # 2030 has no critical load: nothing to solve


@pytest.mark.live_solve
def test_a_period_left_by_the_time_limit_is_named_and_blocks_a_pass(monkeypatch):
    from project_templates import eh_templates as t

    monkeypatch.setattr(dc_backup, "ASSESS_TIME_LIMIT_S", 0.0)
    n, island = _two_periods()
    out = dc_backup.assess(
        n,
        island,
        _dc("genset"),
        years=10,
        prices=dc_backup.pack_prices(t.TEMPLATE_PACK_VERSION),
        **_run(),
    )
    proof = out["proofs"]["genset"]
    note = "Not tried: a window of period 2030, because the assessment reached its time limit."
    assert proof["not_tried_note"] == note
    assert (proof["verdict"], out["verdict"]) == ("not_shown", "not_shown")


def test_a_second_assessment_of_a_project_is_refused_while_one_runs(
    monkeypatch, tmp_path
):
    def inner(project_dir, tpl, mode):
        with pytest.raises(dc_backup.DcBackupBusy, match="already running"):
            dc_backup.assess_project(project_dir, tpl, mode)
        return "first"

    monkeypatch.setattr(dc_backup, "_assess_project", inner)
    assert dc_backup.assess_project(tmp_path, None) == "first"
    assert dc_backup.assess_project(tmp_path, None) == "first"  # released


def test_the_time_limit_leaves_the_page_room_for_the_running_window():
    api = Path(__file__).parents[2] / "frontend/src/api/campusElectrical.ts"
    waits = re.search(r"DC_BACKUP_ASSESS_TIMEOUT_MS = ([\d_]+)", api.read_text())
    assert dc_backup.ASSESS_TIME_LIMIT_S <= int(waits[1]) / 1000 - 120
