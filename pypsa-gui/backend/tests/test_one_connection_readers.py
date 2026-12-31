# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Every reader of a campus run whose project does not say whether two opposite
links are one connection (integrated design, issue 24, condition 9): none
counts "unknown" or "not judged" as a pass, buys or prices a possible half,
or leaves its row out.
"""

import json
from types import SimpleNamespace

import pandas as pd
import pypsa
import pytest

from services import campus_electrical_service as ce
from services import control_strategy as cst
from services import equipment_schedule as es
from services import project_registry, run_actions
from services.adequacy import grid_readiness as G
from services.results_workbook import views_grid as V
from tests.test_campus_electrical_service import hub, hub_network, user_and_db  # noqa: F401 - fixtures
from tests.test_campus_scan_and_grid_code_since_run import _publish
from tests.test_grid_readiness_motor_start import _site

LINKS = "“grid_export” and “grid_import”"
RUN = SimpleNamespace(name="Base", network=pypsa.Network())


def _study(project, texts=None):
    """The campus study, with the investment step, of the hub with an export link beside its import link."""
    n = hub_network(priced=True)
    n.links.loc["grid_import", "p_nom"] = 60.0
    n.add(
        "Link",
        "grid_export",
        bus0=n.links.at["grid_import", "bus1"],
        bus1=n.links.at["grid_import", "bus0"],
        carrier=n.links.at["grid_import", "carrier"],
        p_nom=60.0,
    )
    n.links_t.p0["grid_export"] = n.links_t.p1["grid_export"] = 0.0
    if texts:
        n.links["physical_connection"] = ""
        n.links.loc[["grid_import", "grid_export"], "physical_connection"] = list(texts)
    n.export_to_netcdf(str(project_registry.ensure_project_dir(project) / "network.nc"))
    _publish(
        project, scr_min={"value": 0.01, "clause": "demo clause 1.2", "source": "code"}
    )
    ce.draft(project)
    ce.run(project, {"k": 1, "invest": True, "profile": "pq_test"})
    return ce.campus_dir(project) / "run"


@pytest.fixture
def open_run(hub):  # noqa: F811
    return hub, _study(hub)


def _pair(table, column="group"):
    return table[
        table[column].astype(str).str.contains("GRID_IMPORT|GRID_EXPORT", regex=True)
    ]


def test_every_reader_shows_the_open_question_and_none_reads_a_pass(open_run):
    project, run = open_run
    state = ce.get_state(project)["results"]

    # the scorecard: the outage check and the three strength rows
    d = ce.campus_dir(project).parent
    card = {
        r["id"]: r
        for r in G.grid_readiness(
            d, _site(), "pq_test", profile_dirs=(ce.grid_codes_dir(project),)
        )["rows"]
    }
    assert (
        card[G.PLANNING_ID]["verdict"] == "unknown"
        and LINKS in card[G.PLANNING_ID]["note"]
    )
    for rid in ("campus_scr", "campus_escr", "campus_wscr"):
        assert card[rid]["verdict"] == "unknown" and card[rid]["project_value"] is None
        assert (
            LINKS in card[rid]["note"]
            and card[rid]["target"]["field"] == "physical_connection"
        )

    # the count of checks after the run: the open ones are not passes, and are counted
    rows = state["compliance_invested"]
    late = G.readiness_count(
        {
            k: 0
            for k in (
                "pass",
                "warn",
                "fail",
                "unknown",
                "red_flags",
                "assumed",
                "pass_after_mitigation",
            )
        },
        rows,
    )["after_run"]
    held = [r["check"] for r in rows if r["status_with_measures"] == "unknown"]
    assert "transformer_loading" in held
    assert late["judged"] + late["without_limit"] + late["not_checked"] == len(rows)
    assert late["pass"] == sum(r["status_with_measures"] == "pass" for r in rows)

    # the control strategy proposes nothing and says why
    prop = cst.proposal(project)
    assert (
        prop["state"] == "incomplete" and prop["rows"] == [] and LINKS in prop["reason"]
    )

    # the state the app and the chat read: every group is there, the pair is not judged, nothing is bought for it
    pair = _pair(pd.DataFrame(state["transformers"]))
    assert (
        len(pair) == 1
        and pair["adequate"].isna().all()
        and pair["recommended_unit_mva"].isna().all()
    )
    assert LINKS in pair["note"].item()
    assert any(LINKS in u["reason"] for u in state["unresolved"])
    bought = _pair(pd.DataFrame(state["investment"]), "need")
    assert set(bought["status"]) == {"unresolved"} and bought["capex_eur"].sum() == 0

    # the bare reason beside each, so that no screen takes a sentence apart
    assert pair["not_judged"].item() == pair["note"].item().removeprefix("Not judged: ")
    for r in [*rows, *state["compliance"]]:
        status = r.get("status_with_measures")
        assert ("not_judged" in r) == (
            status == "unknown"
            and LINKS in str(r.get("detail_with_measures", r["detail"]))
        )
    assert {r["not_judged"] for r in rows if "not_judged" in r} == {
        ce.cs.unstated_reason({"": ["grid_export", "grid_import"]})
    }
    assert all(
        LINKS in u["not_judged"] for u in state["unresolved"] if LINKS in u["reason"]
    )
    whole = ce.get_state(project)
    open_ = [u for u in state["unresolved"] if "not_judged" in u]
    assert (
        0
        < whole["owner_assets_not_judged"]
        == len(open_)
        <= whole["owner_assets_unresolved"]
    )
    assert bought["not_judged"].str.startswith("the project does not say").all()


def test_the_planning_contingency_read_has_no_evidence_on_two_halves(open_run):
    """The SH-10b read: a check that is not judged is no evidence, never a pass."""
    project, run = open_run
    revision = 3
    task = {"run": {"stages": {run_actions.CAMPUS: {}}}}
    step = {
        "status": "completed",
        "frozen": {"grid_code": {}},
        "result": {
            "run_files": run_actions.run_files(run),
            "network_revision": revision,
        },
    }
    used = ce._profile_used(run)
    step["frozen"]["grid_code"] = {"id": used["profile"], "digest": used["sha256"]}
    with pytest.MonkeyPatch.context() as m:
        m.setattr(run_actions, "latest", lambda t, name: step)
        got = run_actions.contingency(project, task, revision)
    assert got["state"] == "not_evaluated" and "failing" not in got


def test_the_equipment_schedule_sizes_and_prices_no_possible_half(open_run):
    project, run = open_run
    schedule = es.for_project(project)
    rows = _pair(pd.DataFrame(schedule["rows"]), "asset")
    assert len(rows) >= 1  # shown, not left out
    for empty in ("rating", "quantity", "capex_eur", "library_id"):
        assert rows[empty].isna().all()
    assert set(rows["links_note"]) == {"Not judged: two links may be one connection."}
    assert not [
        r["asset"]
        for r in schedule["rows"]
        if LINKS in r["governing"] and "links_note" not in r
    ]
    flags = {
        r["flag"]
        for r in schedule["rows"]
        if r.get("links_note", "").startswith("Not judged")
    }
    assert flags == {"not_judged"}
    # the reason once: the app shows it below the table
    assert {r["links_reason"] for r in schedule["rows"] if "links_note" in r} == {
        ce.cs.unstated_reason({"": ["grid_export", "grid_import"]})
    }
    assert (
        set(rows["flag"]) == {"not_judged"}
        and rows["governing"].str.contains(LINKS).all()
    )
    assert es.to_xlsx(schedule)
    # "none needed" is a pass on the same flow
    comp = [r for r in schedule["rows"] if r["kind"] == "reactive"]
    assert comp and "none needed" not in str(comp)
    for r in comp:
        assert LINKS in r["governing"] and (
            (r["rating"] or 0) > 0
            or (r["flag"], r["quantity"], r["capex_eur"], r["source"])
            == ("not_judged", None, None, "not sized")
        )


def test_the_bays_at_two_halves_are_marked_as_drawn(open_run):
    """Every reader with a total: one bay too many is priced when the two links are one connection."""
    project, run = open_run
    ends = {f"switchgear {b}" for b in cs_ends(run)}
    rows = [
        r
        for r in ce.get_state(project)["results"]["investment"]
        if r["need"].startswith("switchgear ")
    ]
    bought = {r["need"] for r in rows if r["status"] == "chosen"}
    assert (
        ends & bought
        and {r["need"] for r in rows if r.get("bays_as_drawn")} == ends & bought
    )
    # E6-10: at one of the two ends some feeders have two bays, and why stands behind the note.
    note = "Bays are counted for the links as drawn; there can be fewer once this is stated"
    two = "“{}” has 2 bays: {} A with the 20 % margin, above the 1,250 A of one bay."
    feeders = [
        two.format(*f)
        for f in [
            ("GRID_IMPORT", "1,667"),
            ("GRID_EXPORT", "1,667"),
            ("DC_LOAD", "1,497"),
        ]
    ]
    own = "Bays side by side share the current only when each has its own cable"
    # E2-06: and what the stated motors alone would need.
    motors = (
        "; chosen for the whole load as motors; with the stated motors alone 31.5 kA would do, EUR 60,800 less. To settle "
        "it, state the total motor power of the load in the campus file (motors_total_kw, in kW; 0 for no motors)."
    )
    assert {r["bays_as_drawn"] for r in rows if r.get("bays_as_drawn")} == {
        f"{note}.",
        f"{note}; {' '.join([*feeders, own])}{motors}",
    }
    said = [r for r in es.for_project(project)["rows"] if r["kind"] == "switchgear"]
    marked = [r for r in said if r.get("bays_as_drawn")]
    assert (
        marked
        and {f"switchgear {r['asset'].removesuffix(' switchgear')}" for r in marked}
        <= ends
    )
    assert all(
        ce.cs.SPLIT_BAYS_NOTE in r["governing"] and LINKS in r["governing"]
        for r in marked
    )
    assert all(
        r["links_note"].endswith(
            " Bays are counted for the links as drawn; there can be fewer once this is stated."
        )
        for r in marked
    )
    # The bays follow their current since E6-10; the schedule no longer says that nothing checks it. E2-06: with the
    # motors one place needs more than the largest rating, so it has no bay whose current could be checked.
    unrated = [r for r in said if "not checked" in r["governing"]]
    assert all(
        r["rating"] is None
        and r["governing"].startswith("Above the largest standard rating")
        and r["governing"].endswith("no switchgear rating is chosen.")
        for r in unrated
    )
    assert len(unrated) == 1 < len(said)
    assert not any(
        ce.cs.SPLIT_BAYS_NOTE in r["governing"] for r in said if r not in marked
    )
    assert "count the switchgear bays for the links as drawn" in str(
        V._electrical_design(RUN, project).notes
    )


def cs_ends(run):
    """The two buses of the connection that is not stated."""
    spec = ce.yaml.safe_load((run / ce.cs.CAMPUS_YAML).read_text())["campus"]
    ends = ce.cs.split_buses(spec, ce.cs.run_unstated(run))
    assert len(ends) == 2
    return ends


def test_the_schedule_marks_only_the_rows_the_pair_touches(open_run):
    _, run = open_run
    spec = ce.cs._run_campus_spec(run)["campus"]
    unstated = ce.cs.run_unstated(run)
    end = sorted(ce.cs.split_buses(spec, unstated))[0]

    def judged(asset, kind, rating, governing="g"):
        row = {
            "asset": asset, "kind": kind, "rating": rating, "quantity": 1, "library_id": "X",
            "capex_eur": 5.0, "source": "library", "flag": None, "governing": governing,
        }  # fmt: skip
        return es._not_judged(run, spec, [row])[0]

    assert judged(f"{end} switchgear", "switchgear", 25.0)["bays_as_drawn"]
    for asset, kind, rating in (
        ("OTHER switchgear", "switchgear", 25.0),
        (f"{end} switchgear", "filter", 25.0),
        (f"{end} switchgear", "switchgear", None),
        ("compensation", "reactive", None),
        ("OTHER", "transformer", 40.0),
        ("OTHER", "cable", 1.0),
        (sorted(unstated)[0], "earthing", 1.0),
        ("F1", "filter", 5.0),
    ):
        assert "links_note" not in judged(asset, kind, rating)
    half = judged("+".join(sorted(unstated)), "transformer", 40.0)
    assert half["capex_eur"] is None and half["rating"] is None
    unsized = f"{ce.cs.UNJUDGED_NOTE}why"
    assert judged("F1", "filter", None, unsized)["flag"] == "not_judged"
    assert judged("OTHER", "cable", 1.0, unsized)["flag"] is None
    none = judged("compensation", "reactive", 0.0)
    assert none["rating"] is None and none["flag"] == "not_judged"
    kept = judged("compensation", "reactive", 5.0)
    assert (kept["rating"], kept["capex_eur"], kept["flag"]) == (5.0, 5.0, None)


def test_the_equipment_schedule_of_a_stated_connection_is_sized(hub):  # noqa: F811
    run = _study(hub, texts=("a", "b"))
    assert not ce.cs.run_unstated(run) and "as drawn" not in json.dumps(
        es.for_project(hub)["rows"]
    )
    assert not any(
        "bays_as_drawn" in r for r in ce.get_state(hub)["results"]["investment"]
    )
    rows = _pair(pd.DataFrame(es.for_project(hub)["rows"]), "asset")
    assert rows["rating"].notna().all() and "not_judged" not in set(rows["flag"])


def test_the_workbook_keeps_the_rows_and_counts_no_pass(open_run):
    project, run = open_run
    state = ce.get_state(project)["results"]
    table = V._records("Transformers", "MVA", state["transformers"]).frame
    assert (
        len(_pair(table)) == 1
        and _pair(table)["adequate"].isna().all()
        and LINKS in _pair(table)["note"].item()
    )
    rows = state["compliance"]
    held = [r for r in rows if r["status_as_is"] == "unknown"]
    assert held and V._count(rows, "status_as_is", "pass") == sum(
        r["status_as_is"] == "pass" for r in rows
    )
    keys = {k.label: k.by for k in V._grid_code(RUN, project).keys}
    unknown = sum(
        r["status_with_measures"] == "unknown" for r in state["compliance_invested"]
    )
    assert "the electrical costs leave out" in str(
        V._electrical_design(RUN, project).notes
    )
    assert unknown and keys["Checks unknown with the assets (AC re-solved)"] == {
        V.HORIZON: unknown
    }
    assert len(V._records("PCC compliance", "", rows).frame) == len(rows)


@pytest.mark.parametrize("missing", ["unresolved", "investment"])
def test_the_workbook_reads_a_run_without_one_of_the_two_tables(
    open_run, monkeypatch, missing
):
    """An older run has costs, but not both tables: its page is written, without the note that reads the missing one."""
    project, _run = open_run
    state = ce.get_state(project)
    assert state["results"]["cost"]
    whole = str(V._electrical_design(RUN, project).notes)
    state["results"][missing] = None
    monkeypatch.setattr(ce, "get_state", lambda p: state)
    notes = str(V._electrical_design(RUN, project).notes)
    said = {"unresolved": "leave out", "investment": "links as drawn"}
    assert {k for k, words in said.items() if words in notes} == set(said) - {missing}
    assert all(words in whole for words in said.values())


def test_the_strength_summary_is_kept_with_its_reason(open_run):
    _, run = open_run
    meta = json.loads((run / ce.STRENGTH_META).read_text())
    assert LINKS in meta["unstated_connections"]["reason"]
