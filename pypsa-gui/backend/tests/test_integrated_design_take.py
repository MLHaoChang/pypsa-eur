# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The button "Use this design": the units of a stored design become the project's own (issue 45)."""

# ruff: noqa: F811 -- imported shared fixtures.
from __future__ import annotations

import copy
import dataclasses
import json
import pathlib
import shutil
import types

import pandas as pd
import pytest

from services.integrated_design import candidates as offers
from services.integrated_design import contracts as C
from services.integrated_design import store, take
from services.pypsa_service import PyPSAService
from tests.test_integrated_design_store import RESULT

TEMPLATES = {
    # What a design could add, by unit on offer. Between them: an engine, batteries, a second transformer, purchase
    # years, and units with an hourly profile.
    "eh_datacenter": {"genset_new": 2, "bess_new": 1, "site_transformer (2)": 1},
    "eh_datacenter_staged": {"genset_new_2030": 2, "bess_new_2027": 1},
    "eh_h2_hub": {"wind_new": 3, "bess_new": 2},
}
#: A design can also add engines and no battery, or nothing.
CASES = [
    *TEMPLATES.items(),
    ("eh_datacenter", {"genset_new": 2}),
    ("eh_datacenter", {}),
]


def project(name):
    """The open project of that name: a request works on its session's, which is not the one of this process."""
    (ctx,) = [x for x in PyPSAService._contexts.values() if x.loaded_project == name]
    return ctx


def fixed_prices(n) -> dict:
    """Prices of the tests' own for the units on offer, so that a new version of the libraries changes no sum here.
    Returns the asset library to offer from."""
    from gridspine.templates.campus_assets import load_asset_library

    gens, batteries = n.generators, n.storage_units
    gens.loc[gens.index.str.startswith("genset_new"), "overnight_cost"] = 581_394.9
    batteries.loc[batteries.index.str.startswith("bess_new"), "capital_cost"] = 80_929.057508  # fmt: skip
    library = copy.deepcopy(load_asset_library())
    for row in library["transformers"]:
        row["capex_eur"] = {**row["capex_eur"], "value": 1_034_500}
    return library


@pytest.fixture
def opened(client, monkeypatch):
    """A project from a template, open and saved, with a design in it that adds ``counts``. ``engines``: what one of
    them has today, and what it has at least. ``sizes``: the unit sizes the user entered before the design."""

    def made(tid, counts, unpriced=None, sizes=None, **engines):
        r = client.post(f"/api/projects/from_template/{tid}", params={"name": tid})
        assert r.status_code == 200, r.text
        ctx = project(tid)
        library = fixed_prices(ctx.network)
        if unpriced:
            ctx.network.generators.loc[unpriced, ["overnight_cost", "capital_cost"]] = 0.0  # fmt: skip
        for engine, (now, least) in engines.items():
            ctx.network.generators.loc[engine, ["p_nom", "p_nom_min"]] = [now, least]
        if sizes:
            cfg = ctx.solver_state["solver_config"]
            ctx.solver_state["solver_config"] = dataclasses.replace(cfg, firm_power_unit_mw=sizes)  # fmt: skip
        found = offers.offer(
            ctx.network,
            ctx.solver_state["solver_config"],
            take._island_settings(ctx.storage_dir),
            library=library,
        )
        units = C.UnitSet(counts)
        assert set(units.counts) <= {c.id for c in found.candidates}
        result = types.SimpleNamespace(
            candidates=found.candidates,
            baseline=types.SimpleNamespace(dimensioned=()),
            currency="EUR",
        )
        design = store.Design(store.CURRENT, RESULT, "2026-12-24T10:00:00+00:00")
        monkeypatch.setattr(take, "_chosen", lambda d: (result, units))
        monkeypatch.setattr(take.store, "read", lambda *a: design)
        monkeypatch.setattr(take, "_reached", lambda r: "Reliability goal reached")
        return tid, ctx, found

    return made


def listed(client, name):
    r = client.get(f"/api/projects/{name}/integrated-design/take")
    assert r.status_code == 200, r.text
    return r.json()


def use(client, name, seen):
    return client.post(
        "/api/network/integrated-design/take", json={"project": name, "seen": seen}
    )


def everything(ctx) -> dict:
    """The project as it is: every table, series and setting, and each file of its folder."""
    n = ctx.network
    # Reading the bounds per year makes an empty entry for them (``vintage_service``).
    meta = {k: v for k, v in n.meta.items() if k != "vintage_bounds" or v}
    out = {"meta": json.dumps(meta, sort_keys=True, default=str)}
    for c in n.components.values():
        out[c.name] = c.static.sort_index(axis=1)
        for attr, frame in c.dynamic.items():
            if len(frame.columns):
                out[f"{c.name}.{attr}"] = frame
    out["config"] = dataclasses.asdict(ctx.solver_state["solver_config"])
    folder = pathlib.Path(ctx.storage_dir)
    out["files"] = {
        str(p.relative_to(folder)): p.read_bytes()
        for p in folder.rglob("*")
        if p.suffix in (".json", ".yaml", ".csv")
        # The stored undo of a take is no part of the project: it stays when the take is undone.
        and p.parent.name != "integrated_design_undo"
    }
    return out


def same(a: dict, b: dict) -> list[str]:
    """The names of what differs."""
    out = [k for k in {*a, *b} if k not in a or k not in b]
    for k in {*a} & {*b}:
        if isinstance(a[k], pd.DataFrame):
            x = a[k].dropna(axis=1, how="all")
            y = b[k].dropna(axis=1, how="all")
            try:
                pd.testing.assert_frame_equal(
                    x, y, check_like=True, check_dtype=False, check_names=False
                )
            except AssertionError as exc:
                out.append(f"{k}: {exc}")
        elif a[k] != b[k]:
            out.append(k)
    return out


@pytest.mark.parametrize("tid, counts", CASES)
def test_the_units_go_in_as_the_search_counted_them_and_undo_brings_all_back(
    client, opened, tid, counts
):
    name, ctx, found = opened(tid, counts)
    before = everything(ctx)
    told = listed(client, name)
    assert told["ready"], told
    assert [x["units"] for x in told["adds"]["rows"]] == [
        counts[c.id] for c in found.candidates if c.id in counts
    ]
    r = use(client, name, told["seen"])
    assert r.status_code == 200, r.text

    n = project(name).network
    for c in found.candidates:
        frame = getattr(n, take._TABLES[c.component])
        names = found.members[c.id]
        k = counts.get(c.id, 0)
        assert [x in frame.index for x in names] == [i < k for i in range(len(names))]
        if k:
            assert (frame.loc[list(names[:k]), "p_nom"] == c.unit_size).all()
            assert not frame.loc[list(names[:k]), "p_nom_extendable"].any()
            of = getattr(found.network, take._TABLES[c.component])
            for x in names[:k]:
                pd.testing.assert_series_equal(
                    frame.loc[x], of.loc[x][frame.columns], check_dtype=False
                )
            ours, theirs = (getattr(net, f"{take._TABLES[c.component]}_t") for net in (n, found.network))  # fmt: skip
            for attr, series in theirs.items():
                for x in {*names[:k]} & {*series.columns}:
                    pd.testing.assert_series_equal(ours[attr][x], series[x], check_freq=False)  # fmt: skip
    assert not any(
        getattr(n, df)[f"{size}_extendable"].any() for df, size, _ in take._SIZED
    )

    assert client.post("/api/network/undo").status_code == 200
    after = everything(project(name))
    assert same(before, after) == []


@pytest.mark.parametrize("tid", TEMPLATES)
def test_a_new_unit_has_every_setting_of_the_one_on_offer(client, opened, tid):
    name, ctx, found = opened(tid, TEMPLATES[tid])
    before = ctx.solver_state["solver_config"]
    take_before = (take._island_settings(ctx.storage_dir) or {}).get("units", {})
    r = use(client, name, listed(client, name)["seen"])
    new = r.json()["units"]
    ctx = project(name)
    config = ctx.solver_state["solver_config"]

    def owner(cfg):
        rows = cfg.commercial["value_flows"]["asset_owners"]
        return {x["asset_id"]: (x["component"], x["owner"]) for x in rows}

    for cid, k in TEMPLATES[tid].items():
        source = cid.removesuffix(" (2)")
        for x in found.members[cid][:k]:
            assert x in new
            assert owner(config)[x] == owner(before)[source]
            for field, values in before.finance.items():
                if source != cid and field == "cod_by_asset":
                    continue  # it is built now, not when the first one was
                if field.endswith("_by_asset") and source in values:
                    assert config.finance[field][x] == values[source], field
            left = source in getattr(ctx.network, take._TABLES[next(c.component for c in found.candidates if c.id == cid)]).index  # fmt: skip
            assert (source in owner(config)) == left
    island = take._island_settings(ctx.storage_dir)
    if island:
        named = {
            x
            for cid, k in TEMPLATES[tid].items()
            for x in found.members[cid][:k]
            if cid in take_before
        }
        assert named and named <= set(island["units"])


def test_the_design_solves_as_in_the_search(client, opened):
    """Condition 7: the project's own dispatch costs what the design's did, and the old rows at 0 MW change nothing."""
    from services.integrated_design import normal_operation as normal

    counts = TEMPLATES["eh_datacenter"]
    name, ctx, found = opened("eh_datacenter", counts)
    config, folder = ctx.solver_state["solver_config"], ctx.storage_dir
    searched = found.network.copy()
    for c in found.candidates:
        for x in found.members[c.id][counts.get(c.id, 0) :]:
            searched.remove(c.component, x)
    want = normal.dispatch(searched, config, folder)
    assert use(client, name, listed(client, name)["seen"]).status_code == 200
    ctx = project(name)
    got = normal.dispatch(ctx.network.copy(), ctx.solver_state["solver_config"], folder)
    assert (got.state, want.state) == (C.SERVED, C.SERVED), (got.reason, want.reason)
    assert got.running_eur == pytest.approx(want.running_eur, rel=1e-6)


def test_the_reliability_study_draws_the_same_machines(client, opened):
    from services.adequacy.link_supply import loop_scope
    from services.integrated_design.reliability import assemble_fleet

    counts = {"genset_new": 2}
    name, ctx, found = opened("eh_datacenter", counts)
    config = ctx.solver_state["solver_config"]
    searched = found.network.copy()
    for c in found.candidates:
        for x in found.members[c.id][counts.get(c.id, 0) :]:
            searched.remove(c.component, x)
    assert use(client, name, listed(client, name)["seen"]).status_code == 200
    ctx = project(name)

    def drawn(n, cfg):
        units = assemble_fleet(n, loop_scope(n), cfg=cfg).units
        return sorted((u.name, float(u.q), float(u.mttr_hours)) for u in units if u.q)

    got = drawn(ctx.network, ctx.solver_state["solver_config"])
    assert got == drawn(searched, config)
    assert {x for x, *_ in got} >= set(found.members["genset_new"][:2])


def test_the_list_says_what_comes_and_what_leaves(client, opened):
    name, *_ = opened("eh_datacenter", TEMPLATES["eh_datacenter"])
    told = listed(client, name)
    assert told["headline"] == "The design adds 4 units for € 19 m."
    assert [
        (x["name"], x["units"], x["size"], x["together"], x["price"])
        for x in told["adds"]["rows"]
    ] == [
        ("genset_new", 2, "10 MW", "20 MW", "€ 12 m"),
        ("bess_new", 1, "5 MW", "5 MW", "€ 4.9 m"),
        ("Second transformer beside site_transformer", 1, "80 MW", "80 MW", "€ 2.1 m (assumed)"),
    ]  # fmt: skip
    assert told["holds"]["rows"] == [
        "genset_new: the 2 units above take its place.",
        "bess_new: the unit above takes its place.",
        "bess_smoothing_new leaves the project: the design has none of it.",
    ]
    assert told["notes"] == [take.NOTHING_OPEN, take.UNDO]


def test_a_purchase_year_and_a_budget_are_told(client, opened):
    name, ctx, _ = opened("eh_datacenter_staged", TEMPLATES["eh_datacenter_staged"])
    cfg = ctx.solver_state["solver_config"]
    ctx.solver_state["solver_config"] = dataclasses.replace(
        cfg, capex_budget_per_period={"2027": 1e6, "2030": 5e7}
    )
    told = listed(client, name)
    assert [(x["name"], x["year"]) for x in told["adds"]["rows"]] == [
        ("genset_new_2030", "2030"),
        ("bess_new_2027", "2027"),
    ]
    assert told["budget"] == (
        "The design costs more than the project's budget: € 4.9 m in 2027 (budget € 1 m)."
    )


def edit(client, name, **fields):
    body = {"component_class": "Generator", "names": [name], "updates": fields}
    r = client.patch("/api/network/_bulk", json=body)
    assert r.status_code == 200, r.text


#: The lists the page's own tests show.
EXAMPLES = pathlib.Path(__file__).parents[2] / "frontend/src/pages/results/__fixtures__/integratedDesignTake.json"  # fmt: skip


@pytest.mark.parametrize("tid", ["eh_datacenter", "eh_datacenter_staged"])
def test_the_page_is_tested_with_this_list(client, opened, tid):
    """After a change of the list: put what this says is different into the file."""
    name, *_ = opened(tid, TEMPLATES[tid])
    told = listed(client, name) | {"seen": "the digest"}
    assert json.loads(EXAMPLES.read_text())[tid] == told


def refused(r) -> str:
    assert r.status_code in (409, 422), r.text
    return r.json()["detail"]["message"]


def test_only_the_list_that_was_shown_goes_in(client, opened):
    name, ctx, _ = opened("eh_datacenter", {"genset_new": 1})
    seen = listed(client, name)["seen"]
    before = everything(ctx)
    assert "has changed" in refused(use(client, name, "another list"))
    # A price is on the list too, and one that changes between the list and the click is not what was agreed to.
    edit(client, "genset_new", overnight_cost=6e5)
    refused(use(client, name, seen))
    assert client.post("/api/network/undo").status_code == 200
    assert same(before, everything(project(name))) == []


def test_a_change_during_the_click_is_not_overwritten(client, opened, monkeypatch):
    """The plan is made before the lock is taken: what happens in between must not be lost."""
    name, ctx, _ = opened("eh_datacenter", {"genset_new": 1})
    seen, of = listed(client, name)["seen"], take.of

    def and_then_an_edit(*a):
        plan = of(*a)
        ctx.network.loads.loc[ctx.network.loads.index[0], "p_set"] = 1.0
        return plan

    monkeypatch.setattr(take, "of", and_then_an_edit)
    assert "has changed" in refused(use(client, name, seen))
    assert ctx.network.loads.p_set.iloc[0] == 1.0
    assert "genset_new" in ctx.network.generators.index


def test_no_undo_step_no_change(client, opened, monkeypatch):
    from services import network_undo

    name, ctx, _ = opened("eh_datacenter", {"genset_new": 1})
    seen, before = listed(client, name)["seen"], everything(ctx)
    monkeypatch.setattr(network_undo, "push_undo_snapshot", lambda **k: None)
    assert "undo" in refused(use(client, name, seen))
    assert same(before, everything(project(name))) == []


def test_a_write_that_fails_leaves_nothing_behind(client, opened, monkeypatch):
    name, ctx, _ = opened("eh_datacenter", {"genset_new": 1})
    seen, before = listed(client, name)["seen"], everything(ctx)
    steps = len(ctx.undo.stack)

    def full(*a):
        raise OSError("no space left")

    monkeypatch.setattr(take, "_write_island", full)
    with pytest.raises(OSError):
        use(client, name, seen)
    assert same(before, everything(project(name))) == []
    assert len(project(name).undo.stack) == steps


def test_the_project_says_that_it_holds_the_design_until_it_changes(client, opened):
    name, *_ = opened("eh_datacenter", {"genset_new": 1})
    page = f"/api/projects/{name}/integrated-design"
    assert client.get(page).json()["taken_at"] is None
    assert use(client, name, listed(client, name)["seen"]).status_code == 200
    now = client.get(page).json()
    assert now["taken_at"] and now["text"] == take.W.TAKEN
    # Saved and opened again it still does.
    assert client.post(f"/api/projects/{name}", params={"force": True}).status_code == 200  # fmt: skip
    from services import ic_sensitivity

    design = take.store.read()
    ctx = project(name)
    again = ic_sensitivity._load_saved(str(ctx.storage_dir), name)
    assert take.note_of(again, ctx.storage_dir, design)
    assert same_units(ctx.network, again.network)
    other = dataclasses.replace(design, stored_at="2026-12-25T10:00:00+00:00")
    assert take.note_of(ctx, ctx.storage_dir, other) is None
    edit(client, "genset_new (unit 1)", mttr_hours=48.0)
    assert client.get(page).json()["taken_at"] is None


def test_a_stored_design_is_current_again_after_undo(client, opened, monkeypatch):
    """With real records: current, then taken, then current with the same list."""
    from services import study_chain
    from services.integrated_design import input_values, inputs
    from services.study_chain import record

    read, chosen = store.read, take._chosen
    name, ctx, _ = opened("eh_datacenter", {"genset_new": 2})
    ours = take._chosen(None)
    monkeypatch.setattr(take.store, "read", read)
    monkeypatch.setattr(take, "_chosen", lambda design: chosen(design) and ours)
    folder = pathlib.Path(ctx.storage_dir)
    now, steps = inputs.now(folder, ctx), {}
    for stage in record.DESIGN.stages:
        pinned = {"network_fingerprint": now.network.fingerprint, "files": now.files, "pins": now.pins}  # fmt: skip
        if stage == "upgrade":
            pinned["judged"] = study_chain.stage_limits(folder, stage)
        steps[stage] = store.record_step(folder, stage, **pinned)
    values = input_values.now(ctx, folder)
    store.store_result(folder, dataclasses.replace(RESULT, inputs=values), steps)

    page = f"/api/projects/{name}/integrated-design"
    told = listed(client, name)
    assert told["ready"], told
    assert client.get(page).json()["state"] == store.CURRENT
    assert use(client, name, told["seen"]).status_code == 200
    after = client.get(page).json()
    assert after["state"] != store.CURRENT and after["taken_at"]
    assert not listed(client, name)["ready"]
    assert client.post("/api/network/undo").status_code == 200
    again = client.get(page).json()
    assert (again["state"], again["taken_at"]) == (store.CURRENT, None)
    assert listed(client, name) == told


def same_units(a, b) -> bool:
    return all(
        list(getattr(a, df).index) == list(getattr(b, df).index)
        and (getattr(a, df)["p_nom"] == getattr(b, df)["p_nom"]).all()
        for df in take._TABLES.values()
    )


def test_a_taken_design_is_an_edit_like_any_other(client, opened):
    """The results of the project as it was go, and the edit counter moves."""
    from services import dirty_state

    name, ctx, _ = opened("eh_datacenter", {"genset_new": 1})
    n = ctx.network
    n.generators_t.p = pd.DataFrame(1.0, n.snapshots, n.generators.index)
    seen, was = listed(client, name)["seen"], dirty_state.revision(ctx)
    assert use(client, name, seen).status_code == 200
    ctx = project(name)
    assert ctx.network.generators_t.p.empty
    assert dirty_state.revision(ctx) > was


def test_a_change_of_a_file_during_the_click_is_not_overwritten(client, opened, monkeypatch):  # fmt: skip
    name, ctx, _ = opened("eh_datacenter", {"genset_new": 1})
    path = pathlib.Path(ctx.storage_dir) / "island_config.json"
    seen, of, steps = listed(client, name)["seen"], take.of, len(ctx.undo.stack)

    def and_then_an_edit(*a):
        plan = of(*a)
        path.write_text(path.read_text() + " ")
        return plan

    monkeypatch.setattr(take, "of", and_then_an_edit)
    assert "has changed" in refused(use(client, name, seen))
    assert path.read_text().endswith(" ")
    assert "genset_new" in project(name).network.generators.index
    assert len(project(name).undo.stack) == steps


def test_a_run_that_starts_during_the_click_refuses(client, opened, monkeypatch):
    from services import solve_queue

    name, ctx, _ = opened("eh_datacenter", {"genset_new": 1})
    seen, of, jobs = listed(client, name)["seen"], take.of, []
    monkeypatch.setattr(solve_queue.solve_queue, "list_jobs", lambda: jobs)

    def and_then_a_run(*a):
        jobs.append({"project_key": ctx.registry_key, "status": "running"})
        return of(*a)

    monkeypatch.setattr(take, "of", and_then_a_run)
    assert "under way" in refused(use(client, name, seen))
    assert "genset_new" in project(name).network.generators.index


def test_a_failure_after_the_exchange_puts_all_back(client, opened, monkeypatch):
    from services import network_crud

    name, ctx, _ = opened("eh_h2_hub", TEMPLATES["eh_h2_hub"])
    key = ("generators", "p_max_pu", "wind_new")
    ctx.user_ts[key] = ctx.network.generators_t.p_max_pu["wind_new"]
    ctx.user_ts_meta[key] = {"source": "file"}
    seen, before = listed(client, name)["seen"], everything(ctx)
    steps, real = len(ctx.undo.stack), network_crud.purge_component_side_data

    def then_fails(*a):
        real(*a)
        if a[-1] == "wind_new":
            raise RuntimeError("anything")

    monkeypatch.setattr(network_crud, "purge_component_side_data", then_fails)
    with pytest.raises(RuntimeError):
        use(client, name, seen)
    assert same(before, everything(project(name))) == []
    ctx = project(name)
    assert key in ctx.user_ts and key in ctx.user_ts_meta
    assert not [x for x in (*ctx.user_ts, *ctx.user_ts_meta) if "(unit" in x[2]]
    assert len(project(name).undo.stack) == steps


def test_an_undo_that_cannot_write_changes_nothing_and_can_be_tried_again(client, opened, monkeypatch):  # fmt: skip
    name, ctx, _ = opened("eh_datacenter", TEMPLATES["eh_datacenter"])
    first = everything(ctx)
    assert use(client, name, listed(client, name)["seen"]).status_code == 200
    taken, write = everything(project(name)), take._write_island

    def full(*a):
        raise OSError("no space left")

    monkeypatch.setattr(take, "_write_island", full)
    assert client.post("/api/network/undo").status_code == 500
    assert same(taken, everything(project(name))) == []
    monkeypatch.setattr(take, "_write_island", write)
    assert client.post("/api/network/undo").status_code == 200
    assert same(first, everything(project(name))) == []


def test_it_is_one_step_and_later_edits_are_steps_of_their_own(client, opened):
    name, ctx, _ = opened("eh_datacenter", {"genset_new": 1})
    before, steps = everything(ctx), len(ctx.undo.stack)
    assert use(client, name, listed(client, name)["seen"]).status_code == 200
    assert len(project(name).undo.stack) == steps + 1
    edit(client, "genset_new (unit 1)", mttr_hours=48.0)
    undone = 0
    while "genset_new" not in project(name).network.generators.index:
        assert client.post("/api/network/undo").status_code == 200
        undone += 1
    assert undone <= 2
    assert same(before, everything(project(name))) == []


@pytest.mark.parametrize(
    "file, content, says",
    [
        ("adequacy_common_cause.json", {"groups": [{"id": "g", "members": ["genset_new"]}]}, "common causes"),
        ("adequacy_maintenance.json", {"windows": [{"id": "w", "unit": "genset_new"}]}, "maintenance windows"),
        ("asset_health.json", {"entries": [{"component": "generators", "name": "genset_new"}]}, "outage rates"),
        ("island_cuts.json", {"cuts": [{"unit": "genset_new"}]}, "frequency limits"),
        ("adequacy_worksheet.json", {"rows": [{"asset": "genset_new"}]}, "worksheet"),
        ("adequacy_stress_scenarios.json", {"scenarios": [{"out": ["genset_new"]}]}, "stress scenarios"),
        ("adequacy_maintenance.json", None, "cannot be read"),
    ],
)  # fmt: skip
def test_a_file_that_undo_does_not_hold_and_names_a_unit_refuses(client, opened, file, content, says):  # fmt: skip
    name, ctx, _ = opened("eh_datacenter", {"genset_new": 1})
    text = "{" if content is None else json.dumps(content)
    (pathlib.Path(ctx.storage_dir) / file).write_text(text)
    told = listed(client, name)
    assert not told["ready"] and says.lower() in told["reason"].lower()
    # In the user's words, with a way out, and nobody has clicked yet.
    assert not {" / ", "members", "Nothing was"} & {x for x in (" / ", "members", "Nothing was") if x in told["reason"]}  # fmt: skip
    if content is not None:
        assert "run the integrated design again, or enter the new units by hand" in told["reason"]  # fmt: skip
    if "groups" in (content or {}):
        assert told["reason"].startswith("“genset_new” is also named in the common causes of failures, in “g”. The app")  # fmt: skip


def test_a_place_in_the_3d_view_is_told(client, opened):
    from services import site_service

    name, ctx, _ = opened("eh_datacenter", {"genset_new": 1})
    size = {"length_m": 12.0, "width_m": 3.0, "height_m": 3.0}
    doc = {**site_service.empty_document(), "asset_footprints": {"Generator:genset_new": size, "Generator:genset_1": size}}  # fmt: skip
    site_service.write_sites(pathlib.Path(ctx.storage_dir), doc)
    told = listed(client, name)
    assert f"{take.UNDO} Only the place of “genset_new” in the 3D view does not come back." in told["notes"]  # fmt: skip
    assert use(client, name, told["seen"]).status_code == 200
    left = site_service.read_sites(pathlib.Path(ctx.storage_dir))["asset_footprints"]
    assert [*left] == ["Generator:genset_1"]


def test_the_campus_page_says_which_unit_of_its_file_is_gone(client, opened):
    """The file stays as it is, and undo does not touch it: so the page has to say it, until it is drafted again."""
    from services import campus_electrical_service as ce

    name, ctx, _ = opened("eh_datacenter", {"genset_new": 1})
    folder = pathlib.Path(ctx.storage_dir)
    path = folder / ce.SUBDIR / ce.CAMPUS_FILE
    path.parent.mkdir(exist_ok=True)
    units = {"a": {"pypsa_name": "genset_new"}, "b": {"pypsa_name": "genset_1"}}
    path.write_text(json.dumps({"campus": {"units": units}}))  # JSON is YAML
    before, told = path.read_bytes(), listed(client, name)
    assert take.CAMPUS in told["notes"]
    assert use(client, name, told["seen"]).status_code == 200
    assert client.post(f"/api/projects/{name}", params={"force": True}).status_code == 200  # fmt: skip
    gone = client.get(f"/api/campus-electrical/{name}").json()["site_missing"]
    assert gone == {"genset_new": "removed"}
    assert path.read_bytes() == before


def test_the_list_is_whole_or_refused(client, opened, monkeypatch):
    name, *_ = opened("eh_datacenter", {"genset_new": 1})
    told = listed(client, name)
    assert told["headline"].startswith("The design adds 1 unit for")
    assert (told["adds"]["more"], told["holds"]["more"]) == (0, 0)
    monkeypatch.setattr(take, "MOST_ROWS", 2)
    assert "more than 2 rows" in listed(client, name)["reason"]


def test_no_battery_left_to_bridge_is_told(client, opened):
    name, *_ = opened("eh_datacenter", {"genset_new": 2})
    assert take.NO_BRIDGE in listed(client, name)["notes"]


def test_the_second_transformer_keeps_nothing_of_the_first_but_its_kind(client, opened):
    """Not where its price comes from, nor the date it was built, nor a contract that names it."""
    name, ctx, found = opened("eh_datacenter", {"site_transformer (2)": 1})
    about = {"overnight_cost": {"source": "invoice"}, "mttr_hours": {"source": "sheet"}}
    ctx.network.meta.setdefault("asset_params", {})["Link"] = {"site_transformer": about}  # fmt: skip
    cfg = ctx.solver_state["solver_config"]
    fin = {**cfg.finance, "cod_by_asset": {"site_transformer": "2015-01-01"}}
    ctx.solver_state["solver_config"] = dataclasses.replace(cfg, finance=fin)
    told = listed(client, name)
    assert use(client, name, told["seen"]).status_code == 200
    ctx = project(name)
    assert ctx.network.meta["asset_params"]["Link"] == {
        "site_transformer": about,
        "site_transformer (2)": {"mttr_hours": {"source": "sheet"}},
    }
    row = ctx.network.links.loc["site_transformer (2)"]
    (unit,) = [c for c in found.candidates if c.id == "site_transformer (2)"]
    assert row.overnight_cost * row.p_nom == pytest.approx(unit.capex_eur, abs=0.01)
    dates = ctx.solver_state["solver_config"].finance["cod_by_asset"]
    assert dates == {
        "site_transformer": "2015-01-01"
    }  # no other unit says when, so the list does
    assert any("“site_transformer (2)” has no start date yet" in x for x in told["notes"])  # fmt: skip
    got = take.swapped({"asset_ids": ["t"], "x_by_asset": {"t": 1}}, {"t": ("t2",)}, frozenset(), "s", frozenset({"t"}))  # fmt: skip
    assert got == {"asset_ids": ["t"], "x_by_asset": {"t": 1, "t2": 1}}


def test_an_open_link_without_a_minimum_leaves_and_comes_back(client, opened):
    name, ctx, _ = opened("eh_datacenter", {"genset_new": 1})
    n = ctx.network
    a, b = n.buses.index[:2]
    n.add(
        "Link",
        "tie",
        bus0=a,
        bus1=b,
        p_nom_extendable=True,
        capital_cost=1.0,
        eh_role="",
        outage_range="",
    )
    n.add("Store", "tank", bus=a, e_nom_extendable=True, capital_cost=1.0)
    before, told = everything(ctx), listed(client, name)
    assert {f"{x} leaves the project: the design has none of it." for x in ("tie", "tank")} <= {*told["holds"]["rows"]}  # fmt: skip
    assert use(client, name, told["seen"]).status_code == 200
    n = project(name).network
    assert "tie" not in n.links.index and "tank" not in n.stores.index
    assert {a, b} <= {*n.buses.index}
    assert client.post("/api/network/undo").status_code == 200
    assert same(before, everything(project(name))) == []


def test_two_units_of_one_name_are_refused(client, opened):
    name, ctx, _ = opened("eh_datacenter", {"genset_new": 1})
    n = ctx.network
    n.add("Link", "genset_new", bus0=n.buses.index[0], bus1=n.buses.index[1], p_nom=1.0)  # fmt: skip
    told = listed(client, name)
    assert not told["ready"] and "2 units called “genset_new”" in told["reason"]


def test_a_price_that_is_taken_out_is_told(client, opened):
    name, *_ = opened("eh_datacenter", {"genset_new": 1}, genset_new=(10.0, 10.0))
    rows = listed(client, name)["holds"]["rows"]
    assert "genset_new stays at 10 MW. The site has it already, so its price is taken out." in rows  # fmt: skip


def test_the_list_of_one_project_is_not_that_of_another(client, opened, tmp_path):
    """Two workspaces can hold a project of the same name with the same design."""
    _, ctx, _ = opened("eh_datacenter", {"genset_new": 1})
    args = (ctx.network, ctx.solver_state["solver_config"])
    a, b = (take.of(*args, shutil.copytree(ctx.storage_dir, tmp_path / x), take.store.read()).told for x in "ab")  # fmt: skip
    assert {k: v for k, v in a.items() if k != "seen"} == {k: v for k, v in b.items() if k != "seen"}  # fmt: skip
    assert a["seen"] != b["seen"]
    assert str(tmp_path) not in json.dumps([a, b])


def test_a_waiting_run_or_another_project_refuses(client, opened, monkeypatch):
    from services import solve_queue

    name, ctx, _ = opened("eh_datacenter", {"genset_new": 1})
    seen = listed(client, name)["seen"]
    assert "Another project" in refused(use(client, "other", seen))
    jobs = [{"project_key": ctx.registry_key, "status": "queued"}]
    monkeypatch.setattr(solve_queue.solve_queue, "list_jobs", lambda: jobs)
    assert "waiting" in refused(use(client, name, seen))


def test_a_unit_bought_later_does_nothing_before(client, opened):
    from services.integrated_design import normal_operation as normal

    name, *_ = opened("eh_datacenter_staged", {"genset_new_2030": 2})
    assert use(client, name, listed(client, name)["seen"]).status_code == 200
    ctx = project(name)
    ran = normal.dispatch(ctx.network.copy(), ctx.solver_state["solver_config"], ctx.storage_dir)  # fmt: skip
    assert ran.state == C.SERVED, ran.reason
    made = ran.solved.generators_t.p[["genset_new_2030 (unit 1)", "genset_new_2030 (unit 2)"]]  # fmt: skip
    active = ran.solved.get_active_assets("Generator", 2027)
    assert (made.loc[2027].fillna(0.0).abs() < 1e-9).all().all()
    assert not active["genset_new_2030 (unit 1)"]
    assert ran.solved.get_active_assets("Generator", 2030)["genset_new_2030 (unit 1)"]


# ── the investment case ──────────────────────────────────────────────────────


def invested(ctx) -> dict:
    """What the investment case has as bought: euro and year of each unit it charges."""
    import routers.results as R
    from models.finance import FinanceInputs
    from services.integrated_design import normal_operation
    from services.results import baseline
    from services.results.finance_case import baseline_plan, build_finance_case

    cfg = ctx.solver_state["solver_config"]
    ran = normal_operation.dispatch(ctx.network.copy(), cfg, ctx.storage_dir)
    assert ran.state == C.SERVED, ran.reason
    fin = FinanceInputs.model_validate(cfg.finance)
    baseline.clear_cache()
    today = baseline.solve_baseline(ran.solved, cfg, baseline_plan(ran.solved, cfg))
    case = build_finance_case(ran.solved, cfg, fin, result_df=R._result_df, baseline=today)  # fmt: skip
    return {
        x.name: (x.overnight_cost, case.asset_cod.get(x.name, case.cod).year)
        for x in case.assets
        if x.overnight_cost
    }


def test_the_investment_case_buys_what_the_list_says(client, opened):
    name, _, found = opened("eh_datacenter_staged", TEMPLATES["eh_datacenter_staged"])
    assert use(client, name, listed(client, name)["seen"]).status_code == 200
    price = {c.id: c.capex_eur for c in found.candidates}
    want = {
        "genset_new_2030 (unit 1)": (price["genset_new_2030"], 2030),
        "genset_new_2030 (unit 2)": (price["genset_new_2030"], 2030),
        "bess_new_2027 (unit 1)": (price["bess_new_2027"], 2027),
    }
    got = invested(project(name))
    assert {k: y for k, (_, y) in got.items()} == {k: y for k, (_, y) in want.items()}
    for k, (euro, _) in want.items():
        assert got[k][0] == pytest.approx(euro, abs=0.01)


@pytest.mark.parametrize("counts", [TEMPLATES["eh_datacenter"], {"site_transformer (2)": 1}])  # fmt: skip
def test_the_investment_case_runs_with_a_second_transformer(client, opened, counts):
    """It starts when the other new units do, or, if it is the only one, when those on offer would have."""
    name, ctx, found = opened("eh_datacenter", counts)
    (price,) = [c.capex_eur for c in found.candidates if c.id == "site_transformer (2)"]
    day = ctx.solver_state["solver_config"].finance["cod_by_asset"]["genset_new"]
    told = listed(client, name)
    assert not any("start date" in x for x in told["notes"])
    assert use(client, name, told["seen"]).status_code == 200
    cfg = project(name).solver_state["solver_config"]
    assert cfg.finance["cod_by_asset"]["site_transformer (2)"] == day
    assert cfg.finance_assumed["cod_by_asset"]["value"]["site_transformer (2)"] == day
    assert invested(project(name))["site_transformer (2)"] == (pytest.approx(price, abs=0.01), int(day[:4]))  # fmt: skip


def test_an_entered_unit_size_goes_with_the_units_and_undo_brings_it_back(client, opened):  # fmt: skip
    """Two parts of the undo step hold it: the sizes of the plants' forms and the settings the design changed."""
    own = {"genset_new": 2.5, "site_transformer": 40.0}
    name, *_ = opened("eh_datacenter", {"genset_new": 2}, sizes=own)
    assert use(client, name, listed(client, name)["seen"]).status_code == 200
    after = project(name).solver_state["solver_config"].firm_power_unit_mw
    assert after == {"genset_new (unit 1)": 2.5, "genset_new (unit 2)": 2.5, "site_transformer": 40.0}  # fmt: skip
    assert client.post("/api/network/undo").status_code == 200
    assert project(name).solver_state["solver_config"].firm_power_unit_mw == own


def test_new_units_that_start_on_different_days_leave_it_to_the_user(client, opened):
    name, ctx, _ = opened("eh_datacenter", TEMPLATES["eh_datacenter"])
    cfg = ctx.solver_state["solver_config"]
    fin = {**cfg.finance, "cod_by_asset": {**cfg.finance["cod_by_asset"], "bess_new": "2031-01-01"}}  # fmt: skip
    ctx.solver_state["solver_config"] = dataclasses.replace(cfg, finance=fin)
    told = listed(client, name)
    assert any("“site_transformer (2)” has no start date yet" in x for x in told["notes"])  # fmt: skip


def test_a_unit_without_a_price_is_never_free(client, opened):
    name, ctx, _ = opened("eh_datacenter", {"genset_new": 2, "bess_new": 1}, unpriced="genset_new")  # fmt: skip
    cfg = ctx.solver_state["solver_config"]
    told = listed(client, name)
    assert told["headline"] == (
        "The design adds 3 units for € 4.9 m. “genset_new” has no price yet, so € 4.9 m is not the whole sum."
    )
    assert told["budget"] == ""
    ctx.solver_state["solver_config"] = dataclasses.replace(cfg, capex_budget_per_period={"2030": 1e9})  # fmt: skip
    assert listed(client, name)["budget"] == (
        "“genset_new” has no price yet, so it is not known whether the design keeps to the project's budget."
    )
    assert take._headline(2, 0.0, ["a"], "EUR") == "The design adds 2 units. “a” has no price yet."  # fmt: skip


@pytest.mark.parametrize("budget, over", [(1.45e7, True), (1.8e7, False)])
def test_the_budget_counts_what_the_project_builds_in_any_case(client, opened, budget, over):  # fmt: skip
    name, ctx, _ = opened("eh_datacenter_staged", {"genset_new_2030": 2}, genset_new_2030=(0.0, 10.0))  # fmt: skip
    cfg = ctx.solver_state["solver_config"]
    ctx.solver_state["solver_config"] = dataclasses.replace(cfg, capex_budget_per_period={"2030": budget})  # fmt: skip
    assert listed(client, name)["budget"] == (
        "The design costs more than the project's budget: € 17 m in 2030 (budget € 15 m). That includes € 5.8 m for what the project builds in any case."
        if over
        else ""
    )


def test_the_budget_of_a_project_with_one_period_counts_it_too(client, opened):
    name, ctx, _ = opened("eh_datacenter", {"bess_new": 1}, genset_new=(0.0, 10.0))
    cfg = ctx.solver_state["solver_config"]
    ctx.solver_state["solver_config"] = dataclasses.replace(cfg, capex_budget_per_period={"2030": 8e6})  # fmt: skip
    assert "That includes € 5.8 m" in listed(client, name)["budget"]


def test_a_unit_that_stands_there_is_not_in_the_budget_again(client, opened):
    name, ctx, _ = opened("eh_datacenter", {"bess_new": 1}, genset_new=(10.0, 10.0))
    cfg = ctx.solver_state["solver_config"]
    ctx.solver_state["solver_config"] = dataclasses.replace(cfg, capex_budget_per_period={"2030": 8e6})  # fmt: skip
    assert listed(client, name)["budget"] == ""


def test_the_budget_names_what_the_project_builds_without_a_price(client, opened):
    name, ctx, _ = opened("eh_datacenter", {"bess_new": 1}, unpriced="genset_new", genset_new=(0.0, 10.0))  # fmt: skip
    cfg = ctx.solver_state["solver_config"]
    ctx.solver_state["solver_config"] = dataclasses.replace(cfg, capex_budget_per_period={"2030": 8e6})  # fmt: skip
    assert (
        listed(client, name)["budget"]
        == "“genset_new” has no price yet, so it is not known whether the design keeps to the project's budget."
    )


@pytest.mark.parametrize("today, grows", [(10.0, 10.0), (0.0, 10.0)])
def test_what_the_site_has_is_not_bought_again(client, opened, today, grows):  # fmt: skip
    """10 MW that stand there and 20 MW more are an investment for 20; 10 MW that must be built are one too."""
    name, ctx, _ = opened(
        "eh_datacenter_staged", {"genset_new_2027": 2}, genset_new_2027=(today, grows)
    )
    assert use(client, name, listed(client, name)["seen"]).status_code == 200
    row = project(name).network.generators.loc["genset_new_2027"]
    assert (row.p_nom, bool(row.p_nom_extendable)) == (grows, False)
    bought = invested(project(name))
    new = {"genset_new_2027 (unit 1)", "genset_new_2027 (unit 2)"}
    assert set(bought) == new | (set() if today else {"genset_new_2027"})


def test_one_that_stands_there_never_leaves(client, opened):
    """The search counts an open unit at its smallest size. Taking away what the site has is not for a click to do."""
    name, *_ = opened("eh_datacenter", {"genset_new": 1}, genset_new=(5.0, 0.0))
    told = listed(client, name)
    assert (
        not told["ready"]
        and "has 5 MW today" in told["reason"]
        and "Set its smallest size to 5 MW, and" in told["reason"]
    )


def test_undo_brings_the_investment_back_to_the_euro(client, opened):
    name, ctx, _ = opened("eh_datacenter_staged", TEMPLATES["eh_datacenter_staged"], genset_new_2027=(10.0, 10.0))  # fmt: skip
    before = invested(ctx)
    assert use(client, name, listed(client, name)["seen"]).status_code == 200
    assert invested(project(name)) != before
    assert client.post("/api/network/undo").status_code == 200
    assert invested(project(name)) == before


def test_an_owner_entry_moves_with_all_its_fields():
    rows = [{"asset_id": "a", "component": "Generator", "owner": "me", "share": 0.4}]
    got = take.swapped({"asset_owners": rows}, NEW, GONE, "s")["asset_owners"]
    assert got == [rows[0] | {"asset_id": x} for x in NEW["a"]]


def test_a_design_the_app_could_not_solve_is_refused(client, opened):
    """A line without a size stays as one of 0 MVA, which the app's own check refuses."""
    name, ctx, _ = opened("eh_datacenter", {"genset_new": 1})
    n = ctx.network
    a, b = n.buses.index[:2]
    n.add("Line", "cable", bus0=a, bus1=b, x=0.1, r=0.01, s_nom_extendable=True, capital_cost=1.0)  # fmt: skip
    told = listed(client, name)
    assert (
        not told["ready"]
        and "could not be solved" in told["reason"]
        and told["reason"].endswith(
            "Correct that, and run the integrated design again."
        )
    ), told


def test_one_that_has_to_grow_is_refused(client, opened):
    name, *_ = opened("eh_datacenter", {"genset_new": 1}, genset_new=(5.0, 10.0))
    told = listed(client, name)
    assert not told["ready"] and "as two units" in told["reason"]


# ── settings that name a unit ────────────────────────────────────────────────

NEW, GONE = {"a": ("a1", "a2")}, frozenset({"a", "b"})


@pytest.mark.parametrize(
    "value, after",
    [
        ({"x_by_asset": {"a": [1], "c": [2]}}, {"x_by_asset": {"a1": [1], "a2": [1], "c": [2]}}),
        ({"x_by_asset": {"value": {"b": 1}}}, {"x_by_asset": {"value": {}}}),
        ({"o": [{"asset_id": "a", "owner": "me"}, {"asset_id": "b"}]}, {"o": [{"asset_id": "a1", "owner": "me"}, {"asset_id": "a2", "owner": "me"}]}),
        ({"c": [{"id": "k", "asset_ids": ["c", "a"]}]}, {"c": [{"id": "k", "asset_ids": ["c", "a1", "a2"]}]}),
        ({"firm_power_unit_mw": {"a": 2.5, "c": 1.0}}, {"firm_power_unit_mw": {"a1": 2.5, "a2": 2.5, "c": 1.0}}),
        ({"units": {"a": {"kind": "genset"}}, "n": 1}, {"units": {"a1": {"kind": "genset"}, "a2": {"kind": "genset"}}, "n": 1}),
    ],
)  # fmt: skip
def test_a_setting_moves_to_the_new_units_and_back(value, after):
    assert take.swapped(value, NEW, GONE, "settings") == after
    assert take.put_back(after, value, frozenset({"a1", "a2"}), GONE) == value


def test_a_unit_that_stays_keeps_its_own():
    got = take.swapped({"x_by_asset": {"a": 1}}, NEW, frozenset(), "settings")
    assert got == {"x_by_asset": {"a": 1, "a1": 1, "a2": 1}}


@pytest.mark.parametrize(
    "value",
    [{"rule": "a"}, {"rule": ["b"]}, {"rule": {"a": 1}}, {"o": [{"asset_id": "a", "with": "b"}]}, {"deep": {"rule": [{"unit": "a"}]}}],
)  # fmt: skip
def test_a_place_nobody_knows_is_refused_by_its_name(value):
    with pytest.raises(take.Refused, match="“[ab]” is also named in the settings"):
        take.swapped(value, NEW, GONE, "the settings")


def test_a_setting_is_named_as_on_its_page():
    value = {"commercial": {"contracts": [{"id": "k1", "with": "a"}]}}
    with pytest.raises(take.Refused, match="also named in the contracts and the grid connection, in “k1”"):  # fmt: skip
        take.swapped(value, NEW, GONE, take._SETTINGS)
    own = {"commercial": {"poc_link": "l", "contracts": [contract("k1", "a"), contract("k2")]}}  # fmt: skip
    held = types.SimpleNamespace(commercial={**own["commercial"], "contracts": []})
    with pytest.raises(take.Refused, match="^The contracts and the grid connection, in “k2”: this would"):  # fmt: skip
        take._check_settings(own, held)


def test_a_name_inside_another_one_and_a_kind_are_no_name():
    value = {"rule": "a 2", "ruled": ["ab"], "units": {"c": {"kind": "a"}}}
    assert take.swapped(value, NEW, GONE, "the settings") == value


def test_a_contract_that_would_hold_nothing_is_refused_in_words():
    import pydantic

    class Lease(pydantic.BaseModel):
        asset_ids: list[str] = pydantic.Field(min_length=1)

    with pytest.raises(take.Refused, match="The settings: this would not hold") as exc:
        take.swapped({"lease": Lease(asset_ids=["b"])}, NEW, GONE, "the settings")
    assert "pydantic" not in str(exc.value)


def contract(id_, *names):
    return {"type": "cfd", "id": id_, "strike": 60.0, "tenor_years": 10, "asset_ids": [*names]}  # fmt: skip


def save_contracts(client, name, *contracts):
    stored = project(name).solver_state["solver_config"].commercial
    return client.put("/api/simulation/solver_config", json={"commercial": {**stored, "contracts": [*contracts]}})  # fmt: skip


@pytest.mark.parametrize("first", [["wind_new"], []])
def test_a_contract_on_new_units_alone_goes_with_them(client, opened, first):
    """With and without a contract that the design changed itself."""
    name, ctx, _ = opened("eh_h2_hub", {"wind_new": 2})
    own = [contract("k1", *first)] if first else []
    if own:
        assert save_contracts(client, name, *own).status_code == 200
    assert use(client, name, listed(client, name)["seen"]).status_code == 200
    now = (project(name).solver_state["solver_config"].commercial or {}).get("contracts") or []  # fmt: skip
    r = save_contracts(client, name, *now, contract("k2", "wind_new (unit 1)"))
    assert r.status_code == 200, r.text
    r = client.post("/api/network/undo")
    assert r.status_code == 200, r.text
    assert r.json()["notes"] == [
        "Undo also removed “k2” from the settings, because it was only about units of the design."
    ]
    left = project(name).solver_state["solver_config"].commercial["contracts"]
    assert [(x["id"], x["asset_ids"]) for x in left] == [(x["id"], x["asset_ids"]) for x in own]  # fmt: skip
    assert save_contracts(client, name, *left).status_code == 200


def test_a_battery_list_of_new_units_alone_goes_with_them(client, opened):
    from services.adequacy.island_config import SIDECAR_NAME, validate

    name, ctx, _ = opened("eh_datacenter", {"bess_new": 1})
    path = pathlib.Path(ctx.storage_dir) / SIDECAR_NAME
    island = json.loads(path.read_text())
    island["requirements"].pop("ride_through_storage", None)
    path.write_text(json.dumps(island))
    assert use(client, name, listed(client, name)["seen"]).status_code == 200
    now = json.loads(path.read_text())
    now["requirements"]["ride_through_storage"] = ["bess_new (unit 1)"]
    path.write_text(json.dumps(now))
    r = client.post("/api/network/undo")
    assert r.status_code == 200, r.text
    assert ["every battery counts again" in x for x in r.json()["notes"]] == [True]
    back = json.loads(path.read_text())
    assert back == island
    validate(back)


def test_a_setting_that_named_no_unit_before_forgets_the_new_ones_too(opened):
    _, ctx, _ = opened("eh_datacenter", {"genset_new": 1})
    cfg = ctx.solver_state["solver_config"]
    fin = {**cfg.finance, "cod_by_asset": {**cfg.finance["cod_by_asset"], "g1": "2030-01-01"}}  # fmt: skip
    ctx.solver_state["solver_config"] = dataclasses.replace(cfg, finance=fin)
    path = pathlib.Path(ctx.storage_dir)
    files = {x.name: x.read_bytes() for x in path.iterdir() if x.is_file()}
    undoing = take.Undoing(ctx, {"new": ["g1"], "gone": [], "config": {}, "island": None})  # fmt: skip
    undoing.finish(ctx)
    assert ctx.solver_state["solver_config"] == cfg
    assert all((path / k).read_bytes() == v for k, v in files.items())


@pytest.mark.parametrize("key, field", [("cod_by_asset", "currency"), ("requirements", "requirements")])  # fmt: skip
def test_an_undo_with_settings_that_would_not_hold_changes_nothing(client, opened, monkeypatch, key, field):  # fmt: skip
    name, *_ = opened("eh_datacenter", TEMPLATES["eh_datacenter"])
    assert use(client, name, listed(client, name)["seen"]).status_code == 200
    taken, real = everything(project(name)), take.put_back

    def broken(now, *a, **k):
        out = real(now, *a, **k)
        return {**out, field: 1} if isinstance(out, dict) and key in out else out  # fmt: skip

    monkeypatch.setattr(take, "put_back", broken)
    r = client.post("/api/network/undo")
    assert (r.status_code, "Nothing was undone" in r.text) == (409, True), r.text
    assert same(taken, everything(project(name))) == []
    monkeypatch.setattr(take, "put_back", real)
    assert client.post("/api/network/undo").status_code == 200


def test_settings_that_did_not_hold_before_do_not_stop_an_undo():
    config = types.SimpleNamespace(discount_rate="x")
    take._check_settings({"discount_rate": "y"}, config)
    with pytest.raises(take.Refused, match="discount rate"):
        take._check_settings({"discount_rate": "y"}, types.SimpleNamespace(discount_rate=0.05))  # fmt: skip
    take._check_island({"units": 1}, {"units": 2})


def test_the_settings_without_the_grid_are_checked_before_an_undo(opened):
    _, ctx, _ = opened("eh_datacenter", {"genset_new": 1})
    good = take._island_settings(ctx.storage_dir)
    with pytest.raises(take.Refused, match="Nothing was undone"):
        take._check_island({**good, "requirements": 1}, good)


def test_an_entry_on_loads_stays_without_a_unit():
    lost = []
    now = [
        {"id": "a", "asset_ids": ["b1"], "load_ids": ["l"]},
        {"id": "b", "asset_ids": ["b1"]},
        {"id": "c", "asset_ids": ["b1"]},
        {"id": "d", "asset_ids": []},
    ]
    back = take.put_back(now, [{"id": "c", "asset_ids": ["x"]}], frozenset({"b1"}), frozenset(), lost)  # fmt: skip
    assert back == [
        {"id": "a", "asset_ids": [], "load_ids": ["l"]},
        {"id": "c", "asset_ids": ["x"]},
        {"id": "d", "asset_ids": []},
    ]
    assert lost == ["b"]


@pytest.mark.parametrize("which", ["the common causes of failures", "the settings for running without the grid", "the reliability worksheet"])  # fmt: skip
@pytest.mark.parametrize("content", [None, "{"])
def test_a_file_that_cannot_be_read_is_told(client, opened, which, content):
    """A folder in its place, and a damaged one."""
    from services.adequacy.island_config import SIDECAR_NAME

    name, ctx, _ = opened("eh_datacenter", {"genset_new": 1})
    seen = listed(client, name)["seen"]
    names = {v: k for k, v in take._document_names().items()} | {take._ISLAND: SIDECAR_NAME}  # fmt: skip
    path = pathlib.Path(ctx.storage_dir) / names[which]
    path.unlink(missing_ok=True)
    path.mkdir() if content is None else path.write_text(content)
    before = everything(ctx) if content else None
    told = listed(client, name)
    assert told == {"ready": False, "reason": f"{which[0].upper()}{which[1:]} cannot be read."}  # fmt: skip
    assert "cannot be read. Nothing was changed." in refused(use(client, name, seen))
    if before:
        assert same(before, everything(project(name))) == []


def test_the_new_units_have_the_whole_uploaded_series(client, opened):
    """The network has only the part inside today's time span; a save after the click would make that all there is."""
    name, ctx, _ = opened("eh_h2_hub", {"wind_new": 2})
    n = ctx.network
    hours = pd.date_range(n.snapshots[0], periods=4 * len(n.snapshots), freq="h")
    whole = pd.Series([(i % 10) / 10 for i in range(len(hours))], index=hours)
    key = ("generators", "p_max_pu", "wind_new")
    for x in ("wind_new", "wind_farm"):
        ctx.user_ts[(*key[:2], x)] = whole.copy()
    ctx.user_ts_meta[key] = {"kind": "measured"}
    n.generators_t.p_max_pu["wind_new"] = whole.loc[n.snapshots].to_numpy()
    assert use(client, name, listed(client, name)["seen"]).status_code == 200
    ctx = project(name)
    assert key not in ctx.user_ts and key not in ctx.user_ts_meta
    for x in ("wind_new (unit 1)", "wind_new (unit 2)"):
        pd.testing.assert_series_equal(ctx.user_ts[(*key[:2], x)], whole)
        assert ctx.user_ts_meta[(*key[:2], x)] == {"kind": "measured"}
    r = client.post("/api/network/snapshots", json={"start": str(hours[0]), "end": str(hours[-1]), "freq": "h"})  # fmt: skip
    assert r.status_code == 200, r.text
    shown = project(name).network.generators_t.p_max_pu
    assert len(shown) == len(hours)
    assert shown["wind_new (unit 1)"].to_numpy() == pytest.approx(whole.to_numpy())
    while key not in project(name).user_ts:
        assert client.post("/api/network/undo").status_code == 200
    ctx = project(name)
    pd.testing.assert_series_equal(ctx.user_ts[key], whole, check_names=False, check_freq=False)  # fmt: skip
    assert ctx.user_ts_meta[key] == {"kind": "measured"}
    assert not [x for x in ctx.user_ts if "(unit" in x[2]]


def test_a_second_transformer_has_the_uploads_of_the_first():
    ctx = types.SimpleNamespace(user_ts={("links", "p_max_pu", "t"): [1.0], ("links", "p_max_pu", "u"): [2.0]}, user_ts_meta={})  # fmt: skip
    take._copy_uploads(ctx, types.SimpleNamespace(copies={"links": {"t (2)": "t"}}))
    assert ctx.user_ts == {("links", "p_max_pu", "t"): [1.0], ("links", "p_max_pu", "u"): [2.0], ("links", "p_max_pu", "t (2)"): [1.0]}  # fmt: skip


def test_a_unit_bought_in_a_later_year_keeps_its_price(client, opened):
    """It has a size already, and is still to be paid."""
    name, ctx, _ = opened("eh_datacenter_staged", {"bess_new_2027": 1}, genset_new_2030=(10.0, 10.0))  # fmt: skip
    own = ctx.network.generators.loc["genset_new_2030", "overnight_cost"]
    told = listed(client, name)
    assert "genset_new_2030 stays at 10 MW." in told["holds"]["rows"]
    assert use(client, name, told["seen"]).status_code == 200
    row = project(name).network.generators.loc["genset_new_2030"]
    assert own > 0 and row.overnight_cost == own and row.p_nom == 10.0


def test_the_study_without_the_grid_goes_with_the_old_settings(client, opened):
    from services import campus_electrical_service as ce

    name, ctx, _ = opened("eh_datacenter", {"genset_new": 1})
    study = pathlib.Path(ctx.storage_dir) / ce.SUBDIR / ce.ISLAND_STUDY_FILE
    study.parent.mkdir(exist_ok=True)
    study.write_text("{}")
    seen = listed(client, name)["seen"]
    assert study.exists()
    assert use(client, name, seen).status_code == 200
    assert not study.exists()


@pytest.mark.parametrize("content", ["[]", "3", '{"units": 4}', '{"units": {"a": []}}', "[" * 3000 + "]" * 3000, "[" * 100_000])  # fmt: skip
@pytest.mark.parametrize("which", ["settings", "causes", "sites"])
def test_a_file_with_odd_contents_never_ends_in_an_error(client, opened, which, content):  # fmt: skip
    from services import site_service
    from services.adequacy.island_config import SIDECAR_NAME

    name, ctx, _ = opened("eh_datacenter", {"genset_new": 1})
    file = {"settings": SIDECAR_NAME, "causes": "adequacy_common_cause.json", "sites": site_service.SITES_FILE}[which]  # fmt: skip
    (pathlib.Path(ctx.storage_dir) / file).write_text(content)
    told = listed(client, name)
    if which == "settings":
        assert not told["ready"]
        assert "The settings for running without the grid" in told["reason"]
        assert "The check says" not in told["reason"] and SIDECAR_NAME not in told["reason"]  # fmt: skip


def test_settings_that_do_not_hold_name_the_place_and_no_key(client, opened):
    from services.adequacy.island_config import SIDECAR_NAME

    name, ctx, _ = opened("eh_datacenter", {"genset_new": 1})
    (pathlib.Path(ctx.storage_dir) / SIDECAR_NAME).write_text('{"units": 4}')
    assert listed(client, name)["reason"] == (
        "The settings for running without the grid are not valid. Fix them in the Island block of Grid study (Expert), "
        "then use this design."
    )


@pytest.mark.parametrize("site", [3, None, [], {"placements": 3}, {"asset_footprints": 3}])  # fmt: skip
@pytest.mark.parametrize("where", ["sites", "scene"])
def test_a_3d_file_of_an_odd_shape_never_ends_in_an_error(client, opened, monkeypatch, where, site):  # fmt: skip
    from services import site_service
    from services.site_scene import store as scenes

    name, ctx, _ = opened("eh_datacenter", {"genset_new": 1})
    if where == "sites":
        (pathlib.Path(ctx.storage_dir) / site_service.SITES_FILE).write_text(json.dumps({"sites": [site]}))  # fmt: skip
    else:
        monkeypatch.setattr(scenes, "enabled_site_ids", lambda folder: ["s"])
        monkeypatch.setattr(scenes, "read_scene", lambda folder, one: {"site": site} if isinstance(site, dict) else site)  # fmt: skip
    assert listed(client, name)["ready"]


def test_an_undo_that_fails_in_any_way_keeps_its_step(client, opened, monkeypatch):
    name, *_ = opened("eh_datacenter", {"genset_new": 1})
    assert use(client, name, listed(client, name)["seen"]).status_code == 200
    taken = everything(project(name))

    def broken(*a):
        raise RecursionError

    with monkeypatch.context() as m:
        m.setattr(take.Undoing, "_file_back", broken)
        assert client.post("/api/network/undo").status_code == 500
    assert same(taken, everything(project(name))) == []
    assert client.post("/api/network/undo").status_code == 200
    assert "genset_new" in project(name).network.generators.index


def test_undo_keeps_what_was_changed_since():
    before = {"x_by_asset": {"a": 1, "c": 2}}
    now = {"x_by_asset": {"a1": 7, "a2": 1, "c": 3, "d": 4}}
    back = take.put_back(now, before, frozenset({"a1", "a2"}), GONE)
    assert back == {"x_by_asset": {"a": 1, "c": 3, "d": 4}}


# ── which design may go in ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    "state, says",
    [(store.NONE, "no design yet"), (store.OUT_OF_DATE, "has changed"), (store.UNKNOWN, "cannot tell"), (store.UNREADABLE, "cannot tell")],
)  # fmt: skip
def test_only_a_current_design(state, says):
    with pytest.raises(take.Refused, match=says):
        take._chosen(store.Design(state, RESULT, because=("network",)))


def test_the_chosen_set_goes_in_whatever_its_verdict():
    result, units = take._chosen(store.Design(store.CURRENT, RESULT))
    assert units == RESULT.upgrade.simulated[RESULT.upgrade.chosen].units
