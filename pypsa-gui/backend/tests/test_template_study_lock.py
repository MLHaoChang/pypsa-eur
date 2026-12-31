# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The Energy Hub study of the shipped templates is locked: verdict, hours without supply and cost (task 25, slice 1).

The third lock of ``test_template_figures_lock.py``, which says how to write one anew.

A verdict here is today's, not a wish. The hours are those of the failure data's bad case. Three templates miss their 3
hours a year: both data centres (106 to 113 hours) and the staged concentrator (56 in its first stage). Both microgrids
are "not decided": the hospital feeder alone takes 5.8 hours in its bad case and 2 in its good one. The IPP hybrid has
no such figure: its study is "not established".
"""

from __future__ import annotations

import json

import pytest

from tests import template_figures as F
from tests.test_template_figures_lock import _locked, _templates

DRAWS, SEED = 500, 0
#: The draws have a fixed seed (500 are the first look, the study draws on until it knows), and two runs gave the same
#: hours: a tenth of a percent is room for a unit of another size within the solver's gap.
STUDY = {"cost": (1e-4, 0.0), "hours": (1e-3, 0.0), "unserved_permyriad": (1e-3, 1e-3)}


def study_of(report: dict) -> dict:
    """What the lock keeps of a study's report."""
    certified = report["sections"]["certification"]
    found = certified["payload"] or {}
    stages = found.get("stages") or []
    return {
        "steps": {p["stage"]: p["status"] for p in report["pipeline"]["stages"]},
        "certification": certified["status"],
        "goal_h_per_year": found.get("target_lole_h"),
        "verdict": found.get("verdict"),
        "stage_verdicts": {s["period"]: s["verdict"] for s in stages},
        "draws": found.get("n_samples"),
        "hours": {
            "all": report["mc_lole_h"],
            **{s["period"]: s["lole_h_per_year"] for s in stages},
        },
        "unserved_permyriad": report["achieved_ens_permyriad"],
        "cost": report["cost_at_target_eur"],
        "cost_basis": report["period_basis"],
    }


@pytest.mark.live_solve
@pytest.mark.slow
@pytest.mark.parametrize("tid", _templates())
def test_the_study_of_a_template_is_as_locked(
    tid, client, tmp_projects_dir, bound_ctx, monkeypatch, tmp_path
):
    """As ``template_figures.py study`` runs it. About 7 minutes for all nine on four cores."""
    out = tmp_path / "figures"
    out.mkdir()
    for k, v in {"OUT": out, "DRAWS": DRAWS, "SEED": SEED, "STAGES": F.STAGES}.items():
        monkeypatch.setenv(f"FIGURES_{k}", str(v))
    F.test_study(tid, client, tmp_projects_dir, bound_ctx, monkeypatch, tmp_path)
    report = json.loads((out / f"{tid}.study.json").read_text())["report"]
    _locked("study.json", tid, study_of(report), STUDY)
