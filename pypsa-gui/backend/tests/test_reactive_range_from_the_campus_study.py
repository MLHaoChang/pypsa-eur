# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
# ruff: noqa: F811 - pytest fixtures (hub, user_and_db) are imported and re-bound as arguments
"""The scorecard's reactive row reads the last campus study (engine check E6-01, owner decision REACT-ROW-1).

By hand: a 40 MW load at power factor 0.97 draws 40 x tan(acos 0.97) = 10.02 Mvar and at 0.80 it draws
30.00 Mvar. The EU band at a 40 MW connection is 0.48 x 40 = 19.20 Mvar. The transformer is made nearly
loss-free so that those are the figures at the connection too."""

from __future__ import annotations

import json
import re

import pandas as pd
import pytest
import yaml

from gridspine.static.campus_compliance import Q_TOL, OwnExchange
from gridspine.templates.grid_codes import load_grid_code
from harness import grid_readiness_calculations as R
from services import campus_electrical_service as ce
from services import project_registry
from services.adequacy import grid_readiness as G
from tests.test_campus_electrical_service import hub, hub_network, user_and_db  # noqa: F401 - fixtures

PROFILE = "eu_rfg_dcc_ce"
OPTS = {"k": 1, "n_minus_1": False}
COMP = "campus_sizing_compensation.csv"


def _v(x):
    return {"value": x, "source": "assumed"}


def _study(hub, pf, *, battery_mva=None, opts=OPTS, comp=()):
    """The hub's campus study for a site of power factor ``pf``; without ``battery_mva`` it has no battery."""
    n = hub_network(priced=True)
    if battery_mva is None:
        n.remove("StorageUnit", "bess")
    n.remove("Generator", "pv")
    n.links_t.p0 = n.links_t.p0 * 0 + 40.0
    n.links_t.p1 = -n.links_t.p0
    n.links.loc[:, "efficiency"] = 1.0
    if battery_mva is not None:
        n.storage_units_t.p *= 0.0
    n.export_to_netcdf(str(project_registry.project_dir(hub) / "network.nc"))
    ce.draft(hub, overwrite=True)
    spec = yaml.safe_load(ce.get_state(hub)["campus_yaml"])
    c = spec["campus"]
    c["pcc"]["p_connection_mw"] = _v(40.0)
    c["transformers"]["GRID_IMPORT"].update(
        vk_percent=_v(0.01), vkr_percent=_v(0.001), pfe_kw=_v(0.0), i0_percent=_v(0.0)
    )
    c["units"]["DC_LOAD"]["pf"] = _v(pf)
    if battery_mva is not None:
        c["units"]["BESS"]["s_mva"] = _v(battery_mva)
    if comp:
        c["compensation"] = list(comp)
    ce.save_campus(hub, yaml.safe_dump(spec, sort_keys=False))
    ce.run(hub, opts)
    return spec


def _row(hub, profile=PROFILE):
    return next(
        r
        for r in G.grid_readiness_for(hub, profile, source="saved")["rows"]
        if r["id"] == "reactive_range"
    )


def _run(hub):
    return project_registry.project_dir(hub) / ce.SUBDIR / "run"


def test_without_a_campus_study_the_row_is_unknown_and_says_to_run_it(hub):
    row = _row(hub)
    assert (row["verdict"], row["project_value"]) == ("unknown", None)
    assert row["note"].startswith("No campus study yet. Run the campus study")
    assert (
        row["assumed"] is False
    )  # nothing is judged yet, and the limit is the grid code's own


def test_a_site_inside_the_band_passes_whatever_its_inverters_could_supply(hub):
    """The old row refused it: "Short by" the capability of batteries that this site has no need of."""
    _study(hub, 0.97)
    row = _row(hub)
    assert row["limit"] == pytest.approx(19.2) and row[
        "project_value"
    ] == pytest.approx(10.02, abs=0.02)
    assert row["verdict"] == "pass" and R.disposition(row) == ("checked", "pass")
    assert (
        "The inverters supply nothing" in row["note"]
        and "drawn from the grid" in row["note"]
    )


def test_a_site_outside_the_band_warns_until_it_has_the_bank_the_study_proposes(hub):
    spec = _study(hub, 0.80)
    row = _row(hub)
    assert row["verdict"] == "warn" and R.disposition(row) == ("checked", "warn")
    assert (
        row["project_value"] == pytest.approx(30.0, abs=0.1)
        and "about 30" in row["note"]
    )
    assert re.search(
        r"The study proposes a capacitor bank of 1\d(\.\d+)? Mvar in \d steps?\. ",
        row["note"],
    )
    # The entry is copied from the note as it stands, into the campus file.
    entry = re.search(
        r'Text view, add this line under "campus": (compensation: \[.*\]) Then run the campus study again\.$',
        row["note"],
    ).group(1)
    spec["campus"].update(yaml.safe_load(entry))
    ce.save_campus(hub, yaml.safe_dump(spec, sort_keys=False))
    assert _row(hub)["verdict"] == "unknown" and "out of date" in _row(hub)["note"]
    ce.run(hub, OPTS)
    row = _row(hub)
    assert row["verdict"] == "pass" and row["project_value"] <= 19.2 + 0.011


def test_a_bank_too_small_gets_another_entry_with_a_free_name(hub):
    small = {
        "name": "CAP1",
        "bus": "MV",
        "kind": "capacitor_bank",
        "q_mvar": _v(4.0),
        "steps": 2,
    }
    spec = _study(hub, 0.80, comp=[small])
    note = _row(hub)["note"]
    entry = json.loads(
        re.search(r"add this to its compensation list: (\{.*\}) Then run", note).group(
            1
        )
    )
    assert entry["name"] == "CAP2"
    spec["campus"]["compensation"].append(entry)
    ce.save_campus(hub, yaml.safe_dump(spec, sort_keys=False))
    ce.run(hub, OPTS)
    assert _row(hub)["verdict"] == "pass"


def test_a_bank_whose_step_jumps_across_the_band_is_to_be_split_not_added_to(hub):
    """30 Mvar drawn, limit 8.12: one step of 45 Mvar leaves 15 fed in. Nothing is missing, so there is no entry."""
    bank = {
        "name": "CAP1",
        "bus": "MV",
        "kind": "capacitor_bank",
        "q_mvar": _v(45.0),
        "steps": 1,
    }
    opts = {**OPTS, "pf": 0.98}
    spec = _study(hub, 0.80, comp=[bank], opts=opts)
    row = _row(hub)
    assert row["verdict"] == "warn" and "fed into the grid" in row["note"]
    assert row["note"].endswith(
        " The site's own compensation switches in steps too large for this limit. In the campus file on the "
        "Grid study page, split it into steps of at most 8.122 Mvar each. Then run the campus study again."
    )
    # what the note asks for is enough
    spec["campus"]["compensation"][0]["steps"] = 6
    ce.save_campus(hub, yaml.safe_dump(spec, sort_keys=False))
    ce.run(hub, opts)
    assert _row(hub)["verdict"] == "pass"


def test_batteries_that_correct_the_site_pass_and_the_note_says_what_they_must_do(hub):
    _study(hub, 0.80, battery_mva=60.0)
    row = _row(hub)
    assert row["verdict"] == "pass" and row["project_value"] == pytest.approx(
        19.2, abs=0.02
    )
    assert (
        "The inverters supply 10.8" in row["note"]
        and "assumes that they regulate voltage" in row["note"]
    )


def test_a_power_factor_entered_for_the_site_is_the_limit(hub):
    """0.98 at 40 MW: 8.12 Mvar, under which the site of 10.02 Mvar does not stay."""
    _study(hub, 0.97, opts={**OPTS, "pf": 0.98})
    row = _row(hub)
    assert row["limit"] == pytest.approx(8.1224, abs=1e-3) and row["verdict"] == "warn"
    assert row["source"] == (
        "Power factor 0.98 entered for the campus study. 8.122 Mvar at 40 MW, from the last campus study"
    )


def test_a_study_held_to_another_limit_does_not_answer(hub):
    _study(hub, 0.97)
    f = _run(hub) / "campus_requirement.json"
    f.write_text(json.dumps({**json.loads(f.read_text()), "q_limit_mvar": 30.0}))
    row = _row(hub)
    assert row["verdict"] == "unknown" and row["note"] == (
        "The last campus study was held to another reactive limit than this grid code sets. Run the campus study again."
    )


def test_an_edited_network_puts_the_study_out_of_date(hub):
    _study(hub, 0.97)
    hub_network(priced=True).export_to_netcdf(
        str(project_registry.project_dir(hub) / "network.nc")
    )
    assert _row(hub)["verdict"] == "unknown" and "out of date" in _row(hub)["note"]


def _table(hub, change):
    f = _run(hub) / "campus_reactive.csv"
    t = pd.read_csv(f)
    change(t)
    t.to_csv(f, index=False)


def test_an_unsolved_hour_never_passes(hub):
    _study(hub, 0.97)
    row = _row(hub)

    def last(t):
        t.loc[len(t)] = {
            **t.iloc[0].to_dict(),
            "hour": 23,
            "converged": False,
            "q_final_mvar": float("nan"),
        }

    _table(hub, last)
    got = _row(hub)
    assert (
        got["verdict"] == "unknown"
        and "no solution in 1 of the checked hours," in got["note"]
    )
    assert got["project_value"] == row["project_value"]

    _table(hub, last)
    assert "no solution in 2 of the checked hours," in _row(hub)["note"]

    def none(t):
        t["converged"] = False

    _table(hub, none)
    assert _row(hub)["verdict"] == "unknown" and _row(hub)["project_value"] is None
    assert _row(hub)["note"] == "No hour of the campus study has a load-flow solution."


def test_the_note_says_how_many_hours_the_study_checked_and_how_it_chose_them(hub):
    _study(hub, 0.97)
    f = _run(hub) / "campus_requirement.json"
    req = json.loads(f.read_text())
    assert (req["hours_total"], req["hours_checked"]) == (12, 1)
    said = (
        "The study calculated the load flow of all {} hours and checked the {} in full."
    )
    assert said.format(12, "worst one") in _row(hub)["note"]
    f.write_text(json.dumps({**req, "hours_total": 8760, "hours_checked": 14}))
    assert said.format(8760, "14 worst") in _row(hub)["note"]
    f.write_text(json.dumps({**req, "hours_checked": 12}))
    assert "The study checked all 12 hours in full." in _row(hub)["note"]


@pytest.mark.parametrize(
    "entries, words",
    [
        ([("capacitor_bank", 10.9, 1)], "a capacitor bank of 10.9 Mvar in 1 step"),
        ([("capacitor_bank", 30.0, 2)], "a capacitor bank of 30 Mvar in 2 steps"),
        ([("statcom", 7.25, None)], "a STATCOM of 7.25 Mvar"),
        ([("shunt_reactor", 5.0, None)], "a shunt reactor of 5 Mvar"),
        ([("shunt_reactor", 5.0, None)] * 2, "2 shunt reactors of 5 Mvar each"),
        (
            [("capacitor_bank", 4.0, 1), ("shunt_reactor", 5.0, None)],
            "a capacitor bank of 4 Mvar in 1 step and a shunt reactor of 5 Mvar",
        ),
    ],
)
def test_the_proposal_is_said_in_words(entries, words):
    got = [
        {"kind": k, "q_mvar": _v(q), **({"steps": s} if s else {})}
        for k, q, s in entries
    ]
    assert G._in_words(got) == words


def test_power_fed_into_the_grid_says_so(hub):
    _study(hub, 0.97)

    def turned(t):
        t["q_final_mvar"] = -t["q_final_mvar"]

    _table(hub, turned)
    row = _row(hub)
    assert row["verdict"] == "pass" and "fed into the grid" in row["note"]


def _bare(
    tmp_path, monkeypatch, *, profile=PROFILE, dirs=(), run=None, connection=True
):
    """The row of a project whose campus study says ``run`` (None: no study)."""
    monkeypatch.setattr(G, "_reactive_run", lambda inp: run)
    n = hub_network(priced=True)
    if not connection:
        n.remove("Link", list(n.links.index))
    rows = G.grid_readiness(tmp_path, n, profile, profile_dirs=dirs)["rows"]
    return next(r for r in rows if r["id"] == "reactive_range")


def _judged(pf):
    own = OwnExchange("pass", 5.0, 2030, 3, 0.0, ())
    return {
        "limit": 8.0,
        "p_ref": 40.0,
        "pf": pf,
        "own": own,
        "generating_plant": False,
        "proposal": "",
        "hours": (3, 24),
    }


def test_an_exchange_inside_the_load_flows_tolerance_passes_for_every_reader(
    tmp_path, monkeypatch
):
    """The row's own rule, which the assistant judges by, has the tolerance of the study."""
    for q, reads in ((8.0 + Q_TOL / 2, "pass"), (8.0 + 2 * Q_TOL, "fail")):
        run = _judged(0.98)
        run["own"] = OwnExchange(reads, q, 2030, 3, 0.0, ())
        row = _bare(tmp_path, monkeypatch, run=run)
        assert row["project_value"] > row["limit"]
        assert row["verdict"] == ("pass" if reads == "pass" else "warn")
        assert R.disposition(row) == ("checked", row["verdict"])


def test_with_an_unreadable_grid_code_only_a_stated_power_factor_is_judged(
    tmp_path, monkeypatch
):
    for run in (None, _judged(None)):
        row = _bare(tmp_path, monkeypatch, run=run, profile="no_such_code")
        assert (row["verdict"], row["assumed"]) == ("unknown", True)
        assert "no_such_code" in row["source"]
        assert "no_such_code" in row["note"]
    row = _bare(tmp_path, monkeypatch, run=_judged(0.98), profile="no_such_code")
    assert row["verdict"] == "pass" and row["limit"] == 8.0


def test_a_range_the_grid_code_only_assumes_is_shown_as_assumed(tmp_path, monkeypatch):
    p = load_grid_code(PROFILE, raw=True)
    p["q_range_demand"]["source"] = "assumed"
    (tmp_path / "codes").mkdir()
    (tmp_path / "codes" / "assumed_range.yaml").write_text(json.dumps(p))
    row = _bare(
        tmp_path, monkeypatch, profile="assumed_range", dirs=(tmp_path / "codes",)
    )
    assert row["assumed"] is True and row["verdict"] == "unknown"


def test_without_a_grid_connection_the_row_says_so(tmp_path, monkeypatch):
    row = _bare(tmp_path, monkeypatch, run=_judged(None), connection=False)
    assert row["verdict"] == "unknown" and "No grid connection is tagged" in row["note"]


def test_a_generating_plant_is_not_judged_by_the_limit_for_demand_sites(hub):
    _study(hub, 0.97)
    f = _run(hub) / "campus_requirement.json"
    req = {**json.loads(f.read_text()), "generating_plant": True}
    f.write_text(json.dumps(req))
    assert _row(hub)["verdict"] == "unknown" and "generating plant" in _row(hub)["note"]
    f.write_text(
        json.dumps({**req, "pf": 0.9, "q_limit_mvar": 19.37})
    )  # stated for the site: judged
    assert _row(hub)["verdict"] == "pass"


@pytest.mark.parametrize(
    "name, text",
    [
        ("campus_requirement.json", "{"),
        ("campus_requirement.json", "[]"),
        ("campus_reactive.csv", "hour\n1\n"),
        ("campus_reactive.csv", None),
    ],
)
def test_a_study_that_cannot_be_read_is_unknown_and_says_so(hub, name, text):
    _study(hub, 0.97)
    f = _run(hub) / name
    f.unlink() if text is None else f.write_text(text)
    row = _row(hub)
    assert row["verdict"] == "unknown" and "could not be read" in row["note"]


def test_a_study_whose_record_cannot_be_read_does_not_read_as_out_of_date(hub):
    _study(hub, 0.97)
    (_run(hub) / ce.cs.CAMPUS_MANIFEST).write_text("{")
    row = _row(hub)
    assert row["verdict"] == "unknown" and "could not be read" in row["note"]
    assert "out of date" not in row["note"]


def test_a_warning_without_its_proposal_is_unreadable_not_a_crash(hub):
    _study(hub, 0.80)
    (_run(hub) / COMP).unlink()
    assert (
        _row(hub)["verdict"] == "unknown" and "could not be read" in _row(hub)["note"]
    )
