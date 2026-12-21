# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""DC chain 21, the paths around a mix fork (GK A (64) T1, T3, T4, T5, A4): the base-edit and
class-assignment staleness reads, the run notes `_fork_network` states, and each reader of a
network the mix removed assets from."""

# ruff: noqa: F811 -- imported shared fixtures.
from __future__ import annotations

import json
import threading
from types import SimpleNamespace

import pypsa
import pytest

from services import chat_tools, project_registry, study_chain
from services.solver import bess_roles, firm_power
from services.solver import contingency_dispatch as cd
from services.solver_service import SolverConfig
from services.study import forks as F
from services.study_chain import bundle as B
from services.study_chain import bundle_chain as BC
from services.study_chain import bundle_run as BR
from services.study_chain import mix as M
from tests import test_contingency_dispatch_wiring as TCW
from tests.test_dc21_removed_names import _mark, _three_member_project
from tests.test_firm_power import _cfg as _fp_cfg
from tests.test_firm_power import _small
from tests.test_scenario_bundle_chain import _comparison, _edit_base_ledger, _stage
from tests.test_study_chain_mix import _held_at_zero_net
from tests.test_template_marker import (  # noqa: F401
    baseline,
    dc_marker,
    eh_base,
    write_marker,
)

# ── mix forks of the template base, as the comparison makes them ─────────


def _make(mixes):
    with chat_tools._acting() as (db, user):
        base = project_registry.resolve_project(db, user, "Tool Baseline")
        rows = [
            F.create_bundle_fork(
                db,
                user.id,
                base_row=base,
                bundle_id="m1",
                slot=i,
                overrides={B.CANDIDATE_MIX: m},
                description=f"mix {m}",
                separator=BR.MIX.separator,
            )
            for i, m in enumerate(mixes, 1)
        ]
        dirs = [project_registry.project_dir(r) for r in rows]
        names = [r.name for r in rows]
    return dirs, names


def _run_mix(d, name):
    BC.run_fork(d, name, "r1", threading.Event(), read_keys=B.MIX_READ_KEYS)


@pytest.fixture
def mixed(client, eh_base):
    dirs, names = _make((M.SCGT_HEAVY, M.CC_BESS, M.FREE))
    return SimpleNamespace(base=eh_base, dirs=dirs, names=names)


# ── T1: a base edit reads every mix fork stale (DC 31's path) ────────────


def test_t1_a_base_edit_marks_every_mix_fork_out_of_date(mixed):
    for d, name in zip(mixed.dirs, mixed.names):
        _run_mix(d, name)
    assert [_stage(d, "planning")["status"] for d in mixed.dirs] == ["done"] * 3
    _edit_base_ledger(
        mixed.base, [{"item": "scr_min", "value": 4.0, "source": "template"}]
    )
    for d in mixed.dirs:
        inputs = _stage(d, "inputs")
        assert inputs["status"] == "out_of_date"
        assert "ledger:item:scr_min" in inputs["stale_because"]
        assert _stage(d, "planning")["status"] == "out_of_date"
    figures = _comparison(mixed)
    assert [f["cost"] for f in figures] == [None] * 3


# ── A4: the class assignment of a mix fork's saved candidates ────────────


def _edit_saved(d, name, edit):
    """Edit the fork's saved network without opening it, and save it as the app does."""
    from routers import projects
    from services import ic_sensitivity as ics

    ctx = ics._load_saved(str(d), name)
    edit(ctx.network)
    projects._save_context(ctx, name, storage_dir=d)


def _add_two_units(n):
    bus = n.loads.bus.iloc[0]
    n.add(
        "Generator",
        "cand",
        bus=bus,
        carrier="gas",
        p_nom_extendable=True,
        p_nom_max=10.0,
        capital_cost=1.0e6,
        marginal_cost=500.0,
    )
    n.add("Generator", "fixed", bus=bus, carrier="gas", p_nom=1.0, marginal_cost=500.0)
    n.generators[M.TECHNOLOGY] = ""
    n.generators.loc[["cand", "fixed"], M.TECHNOLOGY] = "ccgt"


def _retag(asset, tech):
    def edit(n):
        n.generators.at[asset, M.TECHNOLOGY] = tech

    return edit


@pytest.fixture
def one_fork(client, eh_base):
    dirs, names = _make((M.FREE,))
    _edit_saved(dirs[0], names[0], _add_two_units)
    _run_mix(dirs[0], names[0])
    assert _stage(dirs[0], "planning")["status"] == "done"
    return dirs[0], names[0]


def _read(d, name, stage):
    state = BC.comparison_state(d, name)
    return next(s for s in state["stages"] if s["stage"] == stage)


def test_a4_a_candidates_class_change_reads_the_mix_fork_out_of_date(one_fork):
    d, name = one_fork
    _edit_saved(d, name, _retag("cand", "scgt"))
    for stage in ("inputs", "planning"):
        got = _read(d, name, stage)
        assert got["status"] == "out_of_date", got
        assert f"ledger:key:{M.CLASSES_KEY}" in got["stale_because"]
        # eh_technology is outside the network fingerprint: the row alone moved
        assert "network" not in got["stale_because"]


@pytest.mark.parametrize(
    "asset,tech",
    [("fixed", "scgt"), ("cand", "ccgt")],
    ids=["not-extendable", "same-class"],
)
def test_a4_an_edit_with_no_class_change_stays_fresh(one_fork, asset, tech):
    d, name = one_fork
    _edit_saved(d, name, _retag(asset, tech))
    for stage in ("inputs", "planning"):
        got = _read(d, name, stage)
        assert (got["status"], got["stale_because"]) == ("done", []), got


# ── T3: `_fork_network` states what names an asset the mix removed ───────


def _stage_run(tmp_path, cfg):
    ctx = SimpleNamespace(
        network=_held_at_zero_net(committable=False),
        solver_state={"solver_config": cfg},
    )
    return BC.StageRun(
        str(tmp_path),
        "fork",
        "r1",
        ctx,
        "fp",
        [],
        {B.CANDIDATE_MIX: M.SCGT_HEAVY},
        threading.Event(),
        None,
    )


def test_t3_a_sidecar_naming_a_removed_asset_is_a_note_of_the_run(tmp_path):
    (tmp_path / "island_config.json").write_text(json.dumps({"ride_through": ["bat"]}))
    (tmp_path / "adequacy_maintenance.json").write_text(
        json.dumps({"windows": [{"component": "fc"}]})
    )
    want = [
        f"island_config.json names bat: {M.NOT_BUILT}",
        f"adequacy_maintenance.json names fc: {M.NOT_BUILT}",
    ]
    r = _stage_run(tmp_path, SolverConfig())
    n, _member = BC._fork_network(r)
    assert "bat" not in n.storage_units.index
    assert [x for x in r.notes if " names " in x] == want

    quiet = _stage_run(tmp_path, SolverConfig())
    BC._fork_network(quiet, notes=False)
    assert quiet.notes == []


def test_t3_a_solver_setting_naming_a_removed_asset_is_a_note_of_the_run(tmp_path):
    r = _stage_run(tmp_path, SolverConfig(firm_power_unit_mw={"fc": 5.0}))
    BC._fork_network(r)
    assert f"solver settings names fc: {M.NOT_BUILT}" in r.notes


# ── T4: a common cause group with every member removed ───────────────────


def test_t4_a_group_with_every_member_removed_is_skipped_not_refused(tmp_path):
    n, storage = _three_member_project(tmp_path)
    island, groups = cd.project_inputs(storage)
    gone = ["genset_1", "genset_2", "genset_3"]
    for g in gone:
        n.remove("Generator", g)
    _mark(n, *(("Generator", g) for g in gone))

    assert cd.scenarios_from_entries(n, [TCW.CC], groups=groups, rates={}) == []
    scenarios, _, sources = cd.resolve(
        n, [TCW.GRID_LOSS, TCW.CC], island=island, groups=groups
    )
    assert [s.kind for s in scenarios] == ["grid_loss"]
    assert not {x for s in scenarios for _c, x in s.outaged} & set(gone)
    assert [s for s in sources if s.get("group") == "gas" and s.get("members")] == []


# ── T5: each other reader of a removed name ──────────────────────────────


def _diagram_names(model):
    from services.adequacy import rbd

    return {c.name for c in rbd.components(model.root)}


def test_t5_maintenance_windows_on_a_removed_unit_do_not_refuse_the_chain(tmp_path):
    """The chain only counts stored windows (`maintenance_note`), and names the removed one."""
    from services.adequacy import ram_inputs

    (tmp_path / ram_inputs.MW_FILE).write_text(
        json.dumps(
            {
                "schema": 1,
                "version": 1,
                "windows": [{"component": "fc", "start_h": 0, "end_h": 24}],
            }
        )
    )
    r = _stage_run(tmp_path, SolverConfig())
    n, _member = BC._fork_network(r)
    assert "fc" not in n.generators.index
    assert f"{ram_inputs.MW_FILE} names fc: {M.NOT_BUILT}" in r.notes
    assert "1 maintenance window stored" in ram_inputs.maintenance_note(tmp_path)


def test_t5_the_fuel_pool_and_switchgear_blocks_leave_a_removed_unit_out():
    from project_templates import eh_templates as T
    from services.adequacy import rbd

    n = T.build_eh_datacenter()
    # solved once: the diagram credits the candidate at its solved size
    n.generators.at["genset_new", "p_nom_opt"] = 10.0
    mixed = n.copy()
    M.apply_mix(mixed, M.FC_PV_BESS)
    assert "genset_new" in M.removed_names(mixed)
    assert "genset_new" in _diagram_names(rbd.template_rbd(n))
    after = _diagram_names(rbd.template_rbd(mixed))
    assert "genset_new" not in after
    # the fuel pool of what is left, and the MV switchgear, are still there
    assert {"genset_1", "genset_2"} <= after
    assert any(x.startswith("MV switchgear") for x in after), after


def test_t5_a_shared_switchgear_group_keeps_only_its_built_member(tmp_path):
    from services.adequacy import ram_inputs as R

    n, storage = TCW._dc_project(tmp_path)
    R.save_groups(
        tmp_path,
        R.load_groups(tmp_path).version,
        [
            {
                "name": "bus",
                "kind": "shared_switchgear",
                "members": ["genset_1", "genset_2"],
                "beta": 0.1,
            }
        ],
        lambda g: None,
    )
    island, groups = cd.project_inputs(storage)
    n.remove("Generator", "genset_2")
    _mark(n, ("Generator", "genset_2"))
    entry = {"kind": "common_cause", "group": "bus"}
    scenarios, _, _sources = cd.resolve(n, [entry], island=island, groups=groups)
    assert [x for _c, x in scenarios[0].outaged] == ["genset_1"]


def test_t5_firm_power_counts_only_what_the_mix_built():
    n = _small()
    n.generators.loc[["ccgt_new", "fuel_cell_new"], "p_nom"] = 0.0
    M.apply_mix(n, M.SCGT_HEAVY)
    assert {"ccgt_new", "fuel_cell_new"} <= M.removed_names(n)
    cfg = _fp_cfg(
        firm_power_k=1,
        firm_power_unit_mw={"fuel_cell_new": 5.0},
        firm_power_bess_duration_h=None,
    )
    n.loads_t.p_set["it"] = [5.0, 8.0]  # two 10 MW gensets cover it with one out
    facts = firm_power.facts(n, cfg)
    assert facts is not None
    assert "fuel_cell_new" not in json.dumps(facts, default=str)
    assert "genset_1" in json.dumps(facts, default=str)


def test_t5_the_role_lookups_read_a_removed_battery_as_absent():
    from services.adequacy import eh_readiness

    n = _small(bess=True)
    n.storage_units[bess_roles.COLUMN] = "both"
    mixed = n.copy()
    M.apply_mix(mixed, M.SCGT_HEAVY)
    assert "bess_new" in M.removed_names(mixed)
    assert set(eh_readiness._bess_roles(n)["units"]) == {"bess_new"}
    got = eh_readiness._bess_roles(mixed)
    assert got is None or (got["units"], got["missing"]) == ({}, [])
    assert bess_roles.scheduled(mixed) == []
    assert bess_roles.notes(mixed) == []
