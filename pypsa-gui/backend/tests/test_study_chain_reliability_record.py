# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The project's own reliability study marks the stage "Reliability" on its study chain (issue 78, PR 2).

``study`` stands in for the study engine and calls the same hooks at the same moments, so that a test can change the
project before, during and after a study. The last tests run the real engine.
"""

from __future__ import annotations

import json
import math
import pathlib
import re
import types

import pytest

from services import project_meta, study_chain
from services.adequacy import eh_report, eh_study, front_runner
from services.reports import chapters
from services.study_chain import bundle as B
from services.study_chain import bundle_chain, marking, ram_stage, study_record
from services.study_chain import record as R
from tests._outage_data_before import PUBLISHED, with_former_outage_data
from tests.test_study_chain_every_site import _call, site  # noqa: F401 - a fixture
from tests.test_study_chain_run_record import Case, _wait

SR = study_record
CENTRE = pytest.mark.parametrize("site", ["eh_datacenter"], indirect=True)


@pytest.fixture
def case(site, session_ctx):  # noqa: F811
    """A solved project; ``case.site`` is what the chat tools are called with."""
    client = site["client"]
    made = Case(client, site["name"], site["folder"], lambda: session_ctx(client))
    made.site = site
    made.run("direct")
    return made


UNJUDGED = SR.NO_VERDICT.format(project="3")


@pytest.fixture
def study(monkeypatch, case):
    """Runs one study with a set verdict; ``during`` happens while it runs."""
    told = types.SimpleNamespace(
        verdict="pass",
        lole=1.0,
        goal=3.0,
        judged=True,
        during=None,
        studied=None,
        status=None,
    )

    def engine(n, pack, cfg, *, lock, on_copy_locked, on_sidecars, on_private_copy, source_ctx, stop_event, store, **_):  # fmt: skip
        with lock:
            on_copy_locked(n)
            stamp = eh_report.input_stamp(source_ctx)
            copied = eh_study._private_copy(n)
        on_sidecars(front_runner.study_basis(case.folder))
        on_private_copy(copied)
        if told.during:
            told.during()
        if told.status == "error":
            raise RuntimeError("no result")
        if told.status == "aborted":
            stop_event.set()
        from services import study_solve

        if told.studied:
            told.studied(copied)
        study_solve.keep(store, copied)
        cert = {
            "verdict": told.verdict,
            "target_lole_h": told.goal,
            "lole_h_per_year": told.lole,
        }
        return {
            "sections": {
                "certification": {"status": "ok", "payload": cert}
                if told.judged
                else {"status": "not_established", "payload": None}
            },
            "input_stamp": stamp,
        }

    monkeypatch.setattr(eh_study, "run_eh_study", engine)

    def run(**set_):
        vars(told).update(
            {
                "verdict": "pass",
                "judged": True,
                "during": None,
                "studied": None,
                "status": None,
            }
            | set_
        )
        started = case.client.post("/api/results/eh_study", json={})
        assert started.status_code == 200, started.text
        state = case.ctx().solver_state
        thread = state["eh_study"]["thread"]
        thread.join(60)
        assert not thread.is_alive()
        return state["eh_study"]

    return run


def _row(case):
    return case.stage("ram")


def _goal(case, hours):
    """The project's own goal, as the Goal card sets it."""
    r = case.client.put("/api/simulation/solver_config", json={"target_lole_h": hours})
    assert r.status_code == 200, r.text
    r = case.client.post(f"/api/projects/{case.name}", params={"force": True})
    assert r.status_code == 200, r.text


def _solve_again(case):
    case.run("direct")


def _entered(case):
    """The project with one entered figure per machine, in place of the good and bad case the templates now ship."""
    n = case.ctx().network
    if getattr(n, "model", None) is not None:
        n.model.solver_model = None  # a network holding one cannot be copied
    before = with_former_outage_data(n, links=PUBLISHED)
    for c in ("generators", "links", "storage_units", "stores"):
        now, former = getattr(n, c), getattr(before, c)
        now.drop(columns=now.columns.difference(former.columns), inplace=True)
        for col in former.columns.intersection(["outage_rate_value", "mttr_hours"]):
            now[col] = former[col]
    case.ctx().network_revision += 1
    return n


def _resize(case, name="genset_new", by=1.0):
    n = case.ctx().network
    n.generators.loc[name, "p_nom_opt"] += by


@CENTRE
def test_a_finished_study_marks_the_stage_with_what_a_copy_would_hand_on(case, study):
    assert _row(case)["status"] == "not_run"
    assert _row(case)["marking"]["by"] == [marking.RELIABILITY_STUDY]
    assert study()["status"] == "done"
    row = _row(case)
    assert (row["status"], row["freshness"], row["state"]) == ("done", "fresh", None)
    record = row["record"]
    n = case.ctx().network
    target = json.loads((case.folder / SR.TABLE_FILE).read_text())[
        "target_availability"
    ]
    run = json.loads((case.folder / SR.TABLE_FILE).read_text())["run_id"]
    copy = ram_stage.exchange(n, target, f"{SR.TABLE_FILE}#{run}", run)
    assert record["constraints_out"] == [R._constraint(c) for c in copy.record["constraints_out"]]  # fmt: skip
    assert record["inputs"]["study"]["sizes"] == SR.sizes(n) != {}
    assert record["verdict"]["state"] == "reached"
    assert row["covers"].startswith(record["verdict"]["line"])


@CENTRE
@pytest.mark.parametrize("limit", [1.0, 0.9], ids=["full", "limited"])
def test_a_limited_connection_is_marked_as_counted(case, study, limit):
    n = case.ctx().network
    n.links["p_max_pu"] = limit
    case.ctx().network_revision += 1
    _solve_again(case)
    study()
    row = _row(case)
    assert (row["status"], row["freshness"]) == ("done", "fresh")
    assert row["record"].get(R.LIMITS_KEY, False) is (limit < 1)
    table = json.loads((case.folder / SR.TABLE_FILE).read_text())
    assert table.get(R.LIMITS_KEY, False) is (limit < 1)


@CENTRE
def test_the_numbers_are_a_three_futures_copys_bit_for_bit(case, study, tmp_path):
    study()
    mine = _row(case)["record"]
    folder = tmp_path / "copy"
    folder.mkdir()
    for name in ("eh_template.json", "metadata.json"):
        (folder / name).write_bytes((case.folder / name).read_bytes())
    fork = bundle_chain.StageRun(
        fork_dir=str(folder), fork_name="copy", run_id="r", ctx=case.ctx(),
        network_fingerprint=mine["inputs"]["network"], ledger_keys=[], overrides={}, stop_event=None,
    )  # fmt: skip
    fork.stop_event = types.SimpleNamespace(is_set=lambda: False)
    bundle_chain._run_ram(fork)
    theirs = study_chain.stored_records(folder)["ram"]

    def bare(rows):
        return [{k: v for k, v in r.items() if k not in ("source", "run")} for r in rows]  # fmt: skip

    assert bare(mine["constraints_out"]) == bare(theirs["constraints_out"])
    assert mine.get("by_period") == theirs.get("by_period")
    assert mine["inputs"]["basis"] == theirs["inputs"]["basis"]


@CENTRE
@pytest.mark.parametrize(
    "change, code",
    [
        (lambda c: c.ctx().network.generators.__setitem__("marginal_cost", 99.0), "network"),
        (_resize, "sizes"),
        (lambda c: c.ctx().network.remove("StorageUnit", "bess_new"), "sizes"),
(lambda c: _goal(c, 5.0), "basis:availability"),
        (lambda c: (c.folder / "island_config.json").write_text("{}"), "study_settings:island"),
    ],
    ids=["network", "size", "asset", "goal", "settings"],
)  # fmt: skip
def test_a_change_of_what_the_study_read_makes_it_out_of_date(
    case, study, change, code
):
    study()
    change(case)
    case.ctx().network_revision += 1
    row = _row(case)
    assert row["status"] == "out_of_date"
    assert code in row["stale_because"]
    only_study = {"sizes", "study_settings:island", "basis:availability"}
    alone = set(row["stale_because"]) <= only_study
    study_run, both = marking.RELIABILITY_STUDY, marking.OPTIMISATION
    assert row["next_run"] == (
        {"runs": [study_run], "text": marking.STUDY_AGAIN}
        if alone
        else {"runs": [both, study_run], "text": marking.BOTH_AGAIN}
    )


@CENTRE
@pytest.mark.parametrize("share, same", [(5e-7, True), (1e-3, False)])
def test_a_size_is_compared_with_a_tolerance_across_any_rounding_step(
    case, study, share, same
):
    n = case.ctx().network
    n.generators.loc["genset_new", "p_nom_opt"] = 12.3456785  # a rounding step
    study()
    _resize(case, by=12.3456785 * share)
    assert (_row(case)["status"] == "done") is same


def test_two_sizes_are_the_same_within_one_part_in_a_million():
    def same(a, b):
        return R.same_sizes({"x": a}, {"x": b})

    assert same(1000.0, 1000.0009) and not same(1000.0, 1000.002)
    assert same(0.0, 9e-7) and not same(0.0, 2e-6)
    assert not R.same_sizes({"x": 1.0}, {"x": 1.0, "y": 0.0})


@CENTRE
def test_a_new_optimisation_on_the_same_inputs_keeps_it(case, study):
    study()
    before = _row(case)["record"]
    _solve_again(case)
    row = _row(case)
    assert (row["status"], row["record"]) == ("done", before)


@CENTRE
@pytest.mark.parametrize("what", ["network", "size", "ledger", "goal", "settings"])
def test_an_edit_during_the_study_leaves_it_out_of_date(case, study, what):
    def edit():
        if what == "network":
            case.ctx().network.generators["marginal_cost"] = 77.0
        elif what == "size":
            _resize(case)
        elif (
            what == "goal"
        ):  # the app saves no project while its study runs; another copy of it may
            config = case.folder / study_chain.SOLVER_FILE
            held = json.loads(config.read_text())
            config.write_text(json.dumps({**held, "target_lole_h": 5.0}))
        elif what == "settings":
            (case.folder / "island_config.json").write_text("{}")
        else:
            marker = case.folder / "eh_template.json"
            held = json.loads(marker.read_text())
            held["ledger"].append({"item": "New", "value": 1, "provenance": "assumed"})
            marker.write_text(json.dumps(held))
        case.ctx().network_revision += 1

    study(during=edit)
    row = _row(case)
    assert row["status"] == "out_of_date"
    assert row["record"]["inputs"]["study"]["sizes"]["Generator genset_new"] > 0
    codes = {
        "network": "network",
        "size": R.SIZES_CODE,
        "ledger": "ledger_new:New",
        "goal": "basis:availability",
        "settings": f"{R.SETTINGS_CODE}:island",
    }
    assert codes[what] in row["stale_because"]


def _no_optimisation(case, _study):
    case.ctx().network.generators["marginal_cost"] = 55.0
    case.ctx().network_revision += 1


def _no_diagram(case, _study):
    n = case.ctx().network
    n.buses["eh_critical"] = False
    case.ctx().network_revision += 1
    _solve_again(case)


@CENTRE
@pytest.mark.parametrize("before", [False, True], ids=["first", "after a record"])
@pytest.mark.parametrize(
    "prepare, ran, words",
    [
        (_no_optimisation, {}, SR.NO_OPTIMISATION),
        (None, {"goal": 7.0}, "a goal of 7 h a year"),
        (None, {"goal": None}, UNJUDGED),
        (None, {"judged": False}, UNJUDGED),
        (None, {"status": "error"}, SR.FAILED),
    ],
    ids=["no optimisation", "other goal", "no goal judged", "no certificate", "failed"],
)
def test_a_study_that_cannot_mark_it_says_so_and_the_last_record_does_not_speak(
    case, study, prepare, ran, words, before
):
    if before:
        study()
    kept = _row(case)["record"]
    if prepare:
        prepare(case, study)
    study(**ran)
    row = _row(case)
    assert row["status"] == "failed"
    assert words in row["attempt"]["reason"]
    assert row["record"] == kept
    if words != SR.FAILED:
        assert row["state"] == "Not finished"
        assert row["covers"] == row["attempt"]["reason"]
    first = [marking.OPTIMISATION] if words == SR.NO_OPTIMISATION else []
    assert row["next_run"]["runs"] == [*first, marking.RELIABILITY_STUDY]
    # The next good study settles it.
    if prepare:
        _solve_again(case)
    study(goal=3.0)
    assert _row(case)["status"] == "done"


@CENTRE
def test_a_project_without_a_goal_is_told_to_set_one(case, study, monkeypatch):
    limits = study_chain.stage_limits
    monkeypatch.setattr(
        study_chain,
        "stage_limits",
        lambda *a: {k: v | {"value": None} for k, v in limits(*a).items()},
    )
    study(goal=None)
    assert _row(case)["attempt"]["reason"] == SR.NO_GOAL


@CENTRE
def test_a_study_the_user_stopped_leaves_the_stage_as_it_was(case, study):
    study()
    before = _row(case)
    assert study(status="aborted")["status"] == "aborted"
    assert _row(case) == before


@CENTRE
def test_the_same_study_again_leaves_the_record_as_it_was(case, study, monkeypatch):
    """Its time included: a stage that read it stays current."""
    study()
    kept, table = _row(case)["record"], (case.folder / SR.TABLE_FILE).read_bytes()
    monkeypatch.setattr(R, "_now", lambda now: "2031-01-01T00:00:00+00:00")
    study()
    assert _row(case)["record"] == kept
    assert (case.folder / SR.TABLE_FILE).read_bytes() == table
    study(verdict="fail", lole=9.0)
    assert _row(case)["record"]["ran_at"].startswith("2031")


@CENTRE
def test_an_edit_that_is_taken_back_makes_it_current_again(case, study):
    study()
    n = case.ctx().network
    before = n.generators["marginal_cost"].copy()
    for costs, status in ((99.0, "out_of_date"), (before, "done")):
        n.generators["marginal_cost"] = costs
        case.ctx().network_revision += 1
        assert _row(case)["status"] == status


@CENTRE
def test_a_project_renamed_during_its_study_gets_the_record(case, study, monkeypatch):
    from services import project_registry

    # as on the user's own computer, where the folder carries the name
    monkeypatch.setattr(project_registry, "_may_move_directory", lambda *a: True)

    def rename():
        r = case.client.post(
            f"/api/projects/{case.name}/rename", json={"new_name": f"{case.name}_new"}
        )
        assert r.status_code == 200, r.text

    study(during=rename)
    assert not (case.folder / SR.TABLE_FILE).exists()
    new = Case(case.client, f"{case.name}_new", None, case.ctx).stage("ram")
    assert new["status"] == "done"


@pytest.mark.parametrize("site", ["eh_microgrid_staged"], indirect=True)
def test_one_stage_without_a_floor_leaves_the_whole_step_open(case, study):
    from services.adequacy.activity import period_blocks

    n = case.ctx().network
    first, last = (int(period_blocks(n.snapshots)[k][0]) for k in (0, -1))
    for df in (n.generators, n.links, n.storage_units):
        df["build_year"] = df["build_year"].where(df["build_year"] > 0, first)
        df["lifetime"] = (last - 1 - df["build_year"]).clip(lower=1).astype(float)
    case.ctx().network_revision += 1
    _solve_again(case)
    study()
    row = _row(case)
    assert row["record"] is None and not (case.folder / SR.TABLE_FILE).exists()
    assert str(last) in row["covers"] and row["state"] == "Not finished"
    # The study gives its own verdict, so the diagram's word on the other stages stays out.
    assert "goal is missed" not in row["covers"]
    assert row["covers"].endswith(ram_stage.NEEDS_DIAGRAM_THEN)
    assert row["next_run"]["runs"] == [marking.OPTIMISATION, marking.RELIABILITY_STUDY]


@CENTRE
def test_a_site_without_any_failure_data_says_what_to_enter(case, study):
    n = _entered(case)
    for df in (n.generators, n.links, n.storage_units):
        df["carrier"], df["outage_rate_value"] = "unknown", math.nan
    case.ctx().network_revision += 1
    _solve_again(case)
    study()
    row = _row(case)
    assert row["record"] is None and row["state"] == "Not finished"
    assert "to meet the goal" in row["covers"] and "target" not in row["covers"]
    assert row["covers"].endswith(ram_stage.NEEDS_OUTAGE_DATA)
    assert row["next_run"]["runs"] == [marking.OPTIMISATION, marking.RELIABILITY_STUDY]


@CENTRE
def test_a_unit_without_failure_data_is_named_beside_the_floor(case, study):
    n = case.ctx().network
    n.generators.loc["genset_1", ["carrier", "outage_range"]] = ["unknown", ""]
    n.generators.loc["genset_1", "outage_rate_value"] = float("nan")
    case.ctx().network_revision += 1
    _solve_again(case)
    study()
    row = _row(case)
    assert "“genset_1” has no failure data" in row["covers"]
    assert "genset_1" in str(row["record"]["assumptions"])


@CENTRE
@pytest.mark.parametrize("bad", [True, False], ids=["both ends", "no bad end"])
def test_a_machine_on_assumed_failure_data_is_named_with_the_end_the_floor_counts(
    case, study, bad
):
    from services.adequacy import rbd
    from services.study_chain import data_gaps

    n = _entered(case)
    n.generators.loc["genset_1", "outage_rate_value"] = float("nan")
    n.generators["outage_range"] = ""
    # 10 failures a year of 100 h: out 1000 / (8760 + 1000) of the time; the good end 2 of 50 h
    ends = {
        "outage_range": "own",
        "failures_per_year_good": 2.0,
        "repair_hours_good": 50.0,
        "failures_per_year_bad": 10.0 if bad else float("nan"),
        "repair_hours_bad": 100.0 if bad else float("nan"),
    }
    for col, v in ends.items():
        n.generators.loc["genset_1", col] = v
    case.ctx().network_revision += 1
    _solve_again(case)
    study()
    record = _row(case)["record"]
    said = [a for a in record["assumptions"] if a["item"].startswith("Failure data of")]
    (q,) = {
        c.q
        for c in rbd.components(rbd.template_rbd(case.ctx().network).root)
        if c.name == "genset_1"
    }
    end, note = ("bad", "") if bad else ("good", SR.NO_BAD_CASE)
    assert said == [
        {
            "item": f"Failure data of “genset_1” are assumed: the firm floor counts the {end} case, "
            f"out {100 * q:.3g} % of the time{note}",
            "provenance": "assumed",
            "moves_result": True,
        }
    ]
    gaps = data_gaps._record_rows({"stages": [_row(case)]})
    assert any("“genset_1” are assumed" in str(g) for g in gaps)


@CENTRE
def test_entered_failure_data_are_no_assumption(case, study):
    study()
    assert "Failure data of “genset_1” are assumed" in str(_row(case)["record"])
    _entered(case)
    _solve_again(case)
    study()
    assert "Failure data of" not in str(_row(case)["record"]["assumptions"])


@CENTRE
def test_a_site_whose_diagram_cannot_be_drawn_stores_nothing(case, study, monkeypatch):
    def refuse(*a, **kw):
        raise ram_stage.NothingHeld(ram_stage.NO_DIAGRAM, None, {})

    monkeypatch.setattr(ram_stage, "exchange", refuse)
    study()
    row = _row(case)
    assert row["record"] is None and not (case.folder / SR.TABLE_FILE).exists()
    assert "there is no reliability diagram" in row["covers"]
    assert row["covers"].endswith(ram_stage.NEEDS_DIAGRAM)
    # a bus or its load changed: the last optimisation no longer matches
    assert row["next_run"]["runs"] == [marking.OPTIMISATION, marking.RELIABILITY_STUDY]


@CENTRE
@pytest.mark.parametrize(
    "verdict, lole, state, words",
    [
        ("fail", 9.0, "missed", "Done, goal missed"),
        ("inconclusive", 3.0, "not_decided", "Done, goal not decided"),
    ],
)
def test_the_studys_own_verdict_stands_beside_it_everywhere(
    case, study, verdict, lole, state, words
):
    _goal(case, 500.0)
    study(verdict=verdict, lole=lole, goal=500.0)
    row = _row(case)
    # the diagram's own check meets the goal and is never the answer
    assert json.loads((case.folder / SR.TABLE_FILE).read_text())["check"][
        "meets_target"
    ]
    assert row["record"]["verdict"]["state"] == state
    assert (row["status"], row["state"]) == ("done", words)
    line = row["record"]["verdict"]["line"]
    from services.adequacy.eh_review import review_report
    from services.adequacy.verdict_line import verdict_line

    held = case.ctx().solver_state["eh_study"]
    told = verdict_line(review_report(held["report"], held)["summary"])
    assert line == told.rstrip(".")
    assert line in row["covers"]
    error, _cards, told = _call(case.site, "study_chain_gate", {"stage": "ram"})
    assert error is None and words in told
    probe = study_chain.context_probe(case.ctx())
    chain = study_chain.chain_state(case.folder, probe)
    chain["stages"] = marking.shown(case.folder, chain["stages"])
    noted = chapters.study_stages_payload(chain)
    assert line in noted["stages"][3]["note"]
    assert noted["stages"][3]["state"] == words


@CENTRE
@pytest.mark.parametrize(
    "table, name", [("generators", "genset_1"), ("links", "grid_import")]
)
def test_a_study_on_other_sizes_says_which(case, study, table, name):
    unit = getattr(case.ctx().network, table).loc[name]
    # a link counts with what it delivers
    out = float(unit["efficiency"]) if table == "links" else 1.0

    def shrink(n):
        getattr(n, table).loc[name, ["p_nom", "p_nom_opt"]] = 4.0

    study(studied=shrink)
    note = _row(case)["record"]["verdict"]["note"]
    assert (
        f"“{name}” with {4 * out:.4g} MW instead of {unit['p_nom'] * out:.4g} MW"
        in note
    )
    assert note in _row(case)["covers"]
    study()
    assert "note" not in _row(case)["record"]["verdict"]


@CENTRE
@pytest.mark.parametrize("damage", ["gone", "changed"])
def test_a_record_without_its_own_table_is_never_done(case, study, damage):
    study()
    table = case.folder / SR.TABLE_FILE
    table.unlink() if damage == "gone" else table.write_text("{}")
    row = _row(case)
    assert row["status"] == "unreadable"
    assert case.client.get(f"/api/projects/{case.name}/flow").status_code == 200


@CENTRE
@pytest.mark.parametrize("before", [True, False], ids=["after a record", "first"])
def test_a_refused_record_keeps_the_last_table_and_the_study(
    case, study, monkeypatch, before
):
    path = case.folder / SR.TABLE_FILE
    if before:
        study()
    table = path.read_bytes() if before else None
    kept = _row(case)["record"]
    real = R.build_record

    def refuse(stage, **kw):
        if stage == "ram":
            raise R.StageRecordError("refused")
        return real(stage, **kw)

    monkeypatch.setattr(R, "build_record", refuse)
    assert study(verdict="fail", lole=9.0)["status"] == "done"
    assert (path.read_bytes() if path.exists() else None) == table
    row = _row(case)
    assert (row["status"], row["record"]) == ("failed", kept)
    assert row["attempt"]["reason"] == SR.NO_EXCHANGE


@CENTRE
def test_a_project_that_is_gone_is_not_brought_back(case, study):
    meta = project_meta.meta_path(case.folder)
    study(during=meta.unlink)
    assert not meta.exists() and not (case.folder / SR.TABLE_FILE).exists()


@CENTRE
def test_a_scenario_copy_keeps_the_record_of_its_own_run(case, study):
    project_meta.update_key(case.folder, B.OVERRIDES_KEY, lambda _: {})
    before = project_meta.read_key(case.folder, study_chain.META_KEY)
    study()
    assert project_meta.read_key(case.folder, study_chain.META_KEY) == before


@CENTRE
def test_a_corrected_calculation_makes_it_out_of_date(case, study, monkeypatch):
    from services.adequacy import engine_revision

    study()
    monkeypatch.setattr(engine_revision, "ENGINE_REVISION", 1000)
    assert _row(case)["stale_because"] == [R.STUDY_CODE]


@CENTRE
def test_a_corrected_solve_makes_it_out_of_date(case, study, monkeypatch):
    from services.solver import solve_rules

    study()
    monkeypatch.setattr(solve_rules, "touching_in", lambda ctx: {"x": 1})
    assert _row(case)["stale_because"] == ["solve_rules"]


def test_a_size_of_minus_zero_is_zero():
    import pypsa

    n = pypsa.Network()
    n.add("Bus", "b")
    n.add("Generator", "g", bus="b", p_nom_extendable=True)
    n.generators["p_nom_opt"] = -0.0
    assert str(SR.sizes(n)) == "{'Generator g': 0.0}"


@CENTRE
def test_saving_and_copying_the_project_keeps_the_record_and_its_table(case, study):
    study()
    record = _row(case)["record"]
    save = f"/api/projects/{case.name}"
    assert case.client.post(save, params={"force": True}).status_code == 200
    assert _row(case)["record"] == record and _row(case)["status"] == "done"
    copied = case.client.post(f"{save}_b", params={"force": True, "rebind": True})
    assert copied.status_code == 200, copied.text
    two = Case(case.client, f"{case.name}_b", None, case.ctx).stage("ram")
    assert (two["status"], two["record"]) == ("done", record)


@CENTRE
def test_no_planning_study_takes_its_floor_or_turns_out_of_date(case, study):
    """The curve and the sizing loops hold a stored floor; the project's own study must not change them unasked."""
    from services import study_state
    from services.adequacy.frontier import ram_for_study

    before = ram_for_study(case.ctx(), case.folder)
    planned = {"ram": before, "project_dir": case.folder}
    study()
    assert _row(case)["status"] == "done"
    assert ram_for_study(case.ctx(), case.folder) == before
    assert before["rows"] == [] and before["state"] == study_chain.RAM_NONE
    assert study_state._ram_record_changed(planned) is False


@CENTRE
def test_the_feedback_runs_planning_record_stays_as_it_is(case, study):
    """Its cuts and floors are its own: a new reliability record adds none and rewrites nothing."""
    from services.study_chain import feedback_store
    from tests.test_chain_feedback_store import DISPATCH, NET, RAM, _driver

    out = feedback_store.run_and_persist(
        case.folder, "run-1", _driver([RAM, DISPATCH]), network_fingerprint=NET
    )
    assert out["status"] == "converged"
    before = study_chain.stored_records(case.folder)[feedback_store.STAGE]
    study()
    after = study_chain.stored_records(case.folder)
    assert after[feedback_store.STAGE] == before
    assert after["ram"]["constraints_out"]
    assert not any(
        c in before["constraints_out"] for c in after["ram"]["constraints_out"]
    )


def _real_study(case):
    started = case.client.post("/api/results/eh_study", json={"mc": {"draws": 100}})
    assert started.status_code == 200, started.text
    state = case.ctx().solver_state
    _wait(lambda: state["eh_study"]["status"] != "running", "the study", timeout=300)
    assert state["eh_study"]["status"] == "done", state["eh_study"]["error"]
    return _row(case)


@pytest.mark.parametrize("site", ["eh_microgrid"], indirect=True)
def test_the_shipped_failure_data_leave_the_microgrid_without_a_floor(case):
    """The floor counts the bad case, where the hospital's feeder alone takes 5.83 of the 3 h/yr."""
    row = _real_study(case)
    assert (row["status"], row["record"]) == ("failed", None)
    assert "there is no firm floor to hand to planning" in row["covers"]
    assert row["covers"].endswith(ram_stage.LOWER_GOAL)


@pytest.mark.parametrize("site", ["eh_microgrid", "eh_site"], indirect=True)
def test_the_real_study_marks_it(case):
    _entered(case)
    _solve_again(case)
    row = _real_study(case)
    assert (row["status"], row["freshness"]) == ("done", "fresh"), row
    assert row["record"]["verdict"]["state"] in R.VERDICTS
    floor = row["record"]["constraints_out"][0]
    assert floor["key"] == R.FIRM_FLOOR and math.isfinite(floor["value"])


@CENTRE
def test_reading_the_step_never_works_out_the_rules_of_a_held_floor(
    case, study, monkeypatch
):
    """They take seconds on a large network, the pages poll this read, and only a planning record can need them."""
    from services.solver import solve_rules

    asked = []
    monkeypatch.setattr(
        solve_rules, "touching_with_a_margin", lambda ctx: asked.append(1) or {"x": 1}
    )
    study()
    assert case.client.get(f"/api/projects/{case.name}/flow").status_code == 200
    assert _row(case)["status"] == "done" and not asked
    probe = study_chain.context_probe(case.ctx())
    study_chain.record_stage(
        case.folder, "planning", network_fingerprint=probe.fingerprint
    )
    rows = study_chain.chain_state(case.folder, probe)["stages"]
    assert asked and "solve_rules" in rows[4]["stale_because"]


def test_an_old_floor_and_an_old_rule_are_one_reason(tmp_path):
    """On a plan built in stages a study's record can lack both; the page asks for one new run."""
    (tmp_path / "metadata.json").write_text("{}")
    floor = {"key": R.FIRM_FLOOR, "direction": "floor", "value": 1.0, "source": "RAM run 1", "run": "1"}  # fmt: skip
    study_chain.record_stage(tmp_path, "inputs")
    study_chain.record_stage(
        tmp_path,
        "ram",
        network_fingerprint="n",
        study=_pins(),
        constraints_out=[floor],
        by_period={"periods": [{"period": 2030, "availability": 0.99}]},
    )
    probe = study_chain.NetworkProbe("n", None, staged=True, solve_rules={"x": 1})
    rows = study_chain.chain_state(tmp_path, probe)["stages"]
    because = next(r for r in rows if r["stage"] == "ram")["stale_because"]
    assert because.count("solve_rules") == 1


@CENTRE
def test_a_step_that_reads_its_attempt_compares_no_network(case, study, monkeypatch):
    study()
    study(status="error")
    monkeypatch.setattr(study_chain, "network_probe", lambda *a: pytest.fail("read"))
    assert _row(case)["status"] == "failed"


@pytest.mark.parametrize("code", [R.SIZES_CODE, R.SETTINGS_CODE, R.STUDY_CODE])
def test_the_page_and_the_report_name_a_cause_in_the_same_words(code):
    page = (
        pathlib.Path(__file__).resolve().parents[2]
        / "frontend/src/components/studyChain/stageChain.tsx"
    ).read_text(encoding="utf-8")
    said = chapters._because_words(code, {})
    assert said != chapters._because_words("no such code", {})
    assert re.search(rf"'{code}'.*'{re.escape(said)}'", page)


@CENTRE
def test_a_study_refused_at_its_start_does_not_leave_the_last_record_current(
    case, study, monkeypatch
):
    from services.adequacy import eh_study_runner

    study()
    kept = _row(case)["record"]
    with monkeypatch.context() as m:
        asked = []
        # the import limit is read on the request, then again as the worker starts
        m.setattr(
            eh_study_runner,
            "_stale_import_cap",
            lambda *a: asked.append(1) or "The import limit changed.",
        )
        study()
        assert asked
    row = _row(case)
    assert (row["status"], row["record"]) == ("failed", kept)


def _model(monkeypatch, theirs):
    """`differences` with plain tables of (size, unavailability) for the two diagrams."""
    from services.adequacy import rbd

    def read(n):
        if theirs is None:
            raise ValueError("no diagram")
        return theirs

    monkeypatch.setattr(rbd, "period_rbds", read)
    monkeypatch.setattr(SR, "_units", lambda models: models)


def test_every_difference_from_the_studys_network_is_counted(monkeypatch):
    ours = {f"u{i}": (1.0, 0.1) for i in range(6)}
    _model(monkeypatch, {**ours, "u0": (2.0, 0.1)})
    assert SR.differences(ours, object()) == (
        "The study worked with “u0” with 2 MW instead of 1 MW; "
        "the firm floor uses the project's own values."
    )
    _model(monkeypatch, {k: (1.0, 0.2) for k in ours} | {"u9": (1.0, 0.1)})
    said = SR.differences(ours, object())
    assert "“u0” with other failure data" in said and "“u2”" in said
    assert "“u3”" not in said and "4 more" in said
    three = {k: (1.0, 0.2) if k in ("u0", "u1", "u2") else v for k, v in ours.items()}
    _model(monkeypatch, three)
    assert "more" not in SR.differences(ours, object())
    _model(monkeypatch, dict(ours))
    assert SR.differences(ours, object()) is None
    _model(monkeypatch, None)
    for studied in (object(), None):
        assert "could not be compared" in SR.differences(ours, studied)


@pytest.mark.parametrize("which", ["revision", "ends", "rules"])
def test_each_correction_of_the_calculation_counts(tmp_path, monkeypatch, which):
    from services.adequacy import assumed_ranges, engine_revision, study_rules

    n = types.SimpleNamespace()
    monkeypatch.setattr(SR, "sizes", lambda n: {})
    monkeypatch.setattr(front_runner, "study_basis_moved", lambda *a: [])
    monkeypatch.setattr(assumed_ranges, "ends_changed", lambda e: which == "ends")
    monkeypatch.setattr(study_rules, "outdated", lambda e, n: which == "rules")
    revision = engine_revision.ENGINE_REVISION - (which == "revision")
    pinned = {
        "sizes": {},
        "files": {},
        "engine": {engine_revision.ENGINE_KEY: revision},
    }
    assert SR.moved(tmp_path, n, pinned) == ([R.STUDY_CODE], False)
    assert SR.moved(tmp_path, None, pinned) == ([R.STUDY_CODE], True)


def test_only_a_table_named_with_its_digest_is_looked_for(tmp_path):
    def lost(artefact):
        return SR.lost_tables(tmp_path, {"ram": {"artefacts": [artefact]}})

    assert lost({"id": "from a copy's own run"}) == {}
    assert "cannot be read" in lost({"sha256": "0"})["ram"]
    (tmp_path / SR.TABLE_FILE).write_text("x")
    assert "has changed" in lost({"sha256": "0"})["ram"]


WRONG = (5, 1.5, True, None, "text", math.nan, 10**400)
#: Stored notes on the calculation that no study writes.
ENGINES = [
    *({"study_rules": v} for v in (*WRONG, {"a": 1}, [1], [None])),
    *({"reliability_engine": v} for v in (1.5, True, None, "9", math.nan, 10**400, [], {})),
    *({"assumed_range_ends": v} for v in (*WRONG, [], {"a": 1}, {"a": [True]}, {"a": [math.nan]}, {"a": [10**400]})),
]  # fmt: skip


def _pins(**new):
    return {"sizes": {"Generator g": 1.0}, "files": {"f": "d"}, "engine": {}} | new


@pytest.mark.parametrize(
    "bad",
    [
        *(_pins(sizes=v) for v in (None, [], [["a", 1.0]], {"g": "1"}, {"g": True}, {"g": math.nan}, {"g": 10**400})),
        *(_pins(files=v) for v in (None, [], {"f": 1}, "")),
        *(_pins(engine=v) for v in (None, [], {"other": 1}, *ENGINES)),
        "text",
    ],
    ids=lambda v: str(v)[:60],
)  # fmt: skip
def test_a_damaged_record_of_a_study_cannot_be_read(tmp_path, bad):
    def row(study, verdict):
        study_chain.record_stage(
            tmp_path, "ram", network_fingerprint="n", study=_pins(), verdict=good
        )
        stored = json.loads(project_meta.meta_path(tmp_path).read_text())
        ram = stored[study_chain.META_KEY]["records"]["ram"]
        ram["inputs"][R.STUDY_PINS], ram["verdict"] = study, verdict
        project_meta.meta_path(tmp_path).write_text(json.dumps(stored))
        return study_chain.chain_state(tmp_path)["stages"][3]["status"]

    good = {"state": "reached", "line": "A line."}
    (tmp_path / "eh_template.json").write_text('{"id": "eh_site", "ledger": []}')
    project_meta.meta_path(tmp_path).write_text("{}")
    assert row(_pins(), good) != "unreadable"
    assert row(bad, good) == "unreadable"
    for verdict in ([], "reached", {"state": "x", "line": "A"}, {"state": "missed"}):
        assert row(_pins(), verdict) == "unreadable"


@CENTRE
def test_the_pages_open_with_a_stored_value_they_cannot_read(case, study):
    study()
    path = project_meta.meta_path(case.folder)
    kept = path.read_text()
    for engine in ENGINES:
        stored = json.loads(kept)
        ram = stored[study_chain.META_KEY]["records"]["ram"]
        ram["inputs"][R.STUDY_PINS]["engine"] |= engine
        path.write_text(json.dumps(stored))
        assert _row(case)["status"] == "unreadable", engine
        r = case.client.get(f"/api/projects/{case.name}/flow")
        assert r.status_code == 200, engine


def test_a_calculation_that_cannot_be_compared_is_not_called_current(
    tmp_path, monkeypatch
):
    from services.adequacy import engine_revision, study_rules

    def refuse(*a):
        raise TypeError("x")

    monkeypatch.setattr(SR, "sizes", lambda n: {})
    monkeypatch.setattr(front_runner, "study_basis_moved", lambda *a: [])
    monkeypatch.setattr(study_rules, "outdated", refuse)
    pinned = {
        "sizes": {},
        "files": {},
        "engine": {engine_revision.ENGINE_KEY: engine_revision.ENGINE_REVISION},
    }
    assert SR.moved(tmp_path, types.SimpleNamespace(), pinned) == ([], True)


def test_an_attempt_names_next_runs_only_when_it_failed():
    at = "2026-01-01T00:00:00+00:00"
    good = {"status": "failed", "reason": "x", "at": at, R.NEXT_RUNS: ["a"]}
    assert R.validate_attempt(good)[R.NEXT_RUNS] == ["a"]
    for bad in ({"status": "running"}, *({R.NEXT_RUNS: v} for v in ([], "a", [1]))):
        with pytest.raises(R.StageRecordError):
            R.validate_attempt({**good, **bad})


def test_a_project_that_was_never_saved_records_nothing():
    record = SR.StudyRecord(types.SimpleNamespace(storage_dir=None), {})
    record.read_inputs()
    record.keep_network(None)
    record.write("done", {})
    record.write("failed")


def test_only_the_studys_own_solve_is_compared_with(monkeypatch):
    from services import study_solve

    monkeypatch.setattr(study_solve, "run_id", lambda r: (r or {}).get("id"))
    held = {study_solve.KEY: {"network": "n", "run_id": "a"}}
    assert study_solve.network_of(held, {"id": "a"}) == "n"
    for store, record in (
        (held, {"id": "b"}), (held, None), (None, {"id": "a"}), ({study_solve.KEY: 1}, {"id": "a"}),
    ):  # fmt: skip
        assert study_solve.network_of(store, record) is None


@CENTRE
def test_a_curve_that_held_a_copys_floor_notices_when_it_is_replaced(case, study):
    from services import study_state

    study_chain.record_stage(case.folder, "ram", network_fingerprint="n")
    held = R.record_fingerprint(study_chain.stored_records(case.folder)["ram"])
    curve = {"ram": {"record_fingerprint": held}, "project_dir": case.folder}
    assert study_state._ram_record_changed(curve) is False
    study()
    assert study_state._ram_record_changed(curve) is True


@CENTRE
def test_what_cannot_be_compared_is_never_called_current(case, study, monkeypatch):
    study()
    monkeypatch.setattr(SR, "moved", lambda *a: ([], True))
    row = _row(case)
    assert (row["status"], row["freshness"]) == ("done", "unknown")


@CENTRE
def test_the_studys_answer_stands_apart_from_what_it_gives_planning(case, study):
    study()
    row = _row(case)
    answer, planning = row["covers"].split("\n")
    assert answer == f"{row['record']['verdict']['line']}."
    assert planning.startswith(marking.FOR_PLANNING)
    chain = {"stages": [row], "criteria_judged": None}
    assert chapters._stage_note(chain["stages"][0], {}) == f"{answer} {planning}"


def test_what_helps_where_there_is_no_floor():
    helps = ram_stage._what_helps
    assert helps(["all out"]) == ram_stage.LOWER_GOAL
    assert (
        helps(["all out", "all out (no outage data for a)"])
        == ram_stage.NEEDS_OUTAGE_DATA
    )
    for step in (ram_stage.LOWER_GOAL, ram_stage.NEEDS_OUTAGE_DATA):
        held = ram_stage.NothingHeld("r", None, {}, step)
        assert held.network_edit is (step != ram_stage.LOWER_GOAL)


def test_every_setting_a_study_pins_has_a_name_on_the_page_and_in_the_report():
    from services import solve_capture

    page = (
        pathlib.Path(__file__).parents[2]
        / "frontend/src/components/studyChain/stageChain.tsx"
    ).read_text()
    codes = {SR.setting_of(name) for name in solve_capture.sidecars()}
    assert len(codes) == len(solve_capture.sidecars())
    assert codes == set(chapters._SETTING_WORDS)
    for code, words in chapters._SETTING_WORDS.items():
        assert chapters._because_words(code, {}) == words
        assert any(f"'{code}': {q}{words}{q}" in page for q in "'\""), code
    other = chapters._because_words(SR.setting_of("other.json"), {})
    assert other == "a reliability setting has changed" and other in page
