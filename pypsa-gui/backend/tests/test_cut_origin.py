"""
E8-35: applied frequency cuts say which site they were found for.

The hub of the cuts loop's end-to-end test, solved by the app's own solve, so every record is the app's. The finder's
case: the cuts are found at a 20 MW load, then the load falls to 16 MW.
"""

# ruff: noqa: F401, F811 - fixtures are imported by name
import contextlib
import json
import queue
import shutil
import threading
from types import SimpleNamespace

import pandas as pd
import pypsa
import pytest
from fastapi import HTTPException

from services import campus_electrical_service as ce
from services import campus_island_cuts as cic
from services import project_registry
from services.pypsa_service import PyPSAService
from services.solver import cut_origin as co
from services.solver import island as isl
from services.solver_service import SolverConfig
from tests.test_campus_island_cuts import (
    _propose,
    _ready,
    _resolve,
    _row,
    _wait_done,
    ext_hub,
    saved,
)
from tests.test_campus_island_cuts_e2e import SETTINGS, _network, _sidecar, user_and_db
from tests.test_campus_island_service import project


ON = SolverConfig(island_constraints=True)


def _dir(row):
    return project_registry.project_dir(row)


def _file(row):
    path = _dir(row) / cic.CUTS_FILE
    return json.loads(path.read_text()) if path.is_file() else None


@contextlib.contextmanager
def _edited(row):
    path = str(_dir(row) / "network.nc")
    n = pypsa.Network(path)
    yield n
    n.export_to_netcdf(path)


def _solve(row):
    """The app's solve of the saved project, saved again as the queue does."""
    from services.solver_service import run_simulation
    from services.workflow_tools import _load_context

    d, ctx = _dir(row), _load_context(row)
    cfg = ctx.solver_state["solver_config"]
    log = queue.SimpleQueue()
    with PyPSAService.solving_context(ctx):
        status, condition = run_simulation(
            cfg,
            ctx.network,
            threading.Lock(),
            threading.Event(),
            log,
            state_update=lambda **kw: None,
            uc_check=False,
        )
    if status not in ("ok", "optimal"):
        lines = [str(log.get()) for _ in range(log.qsize())]
        raise RuntimeError(
            f"the hub solve ended {status}: {condition}\n" + "\n".join(lines[-15:])
        )
    ctx.network.export_to_netcdf(str(d / "network.nc"))
    return float(ctx.network.objective)


def _search(row):
    return cic.apply_loop(
        row,
        solve=_solve,
        rerun=lambda p: cic._rerun(p, SETTINGS),
        stop_event=threading.Event(),
    )


def _solved(row):
    return pypsa.Network(str(_dir(row) / "network.nc"))


def _battery(row):
    return float(_solved(row).storage_units.at["bess", "p_nom_opt"])


def _of_solve(row):
    return co.of_solve(_solved(row), project_dir=_dir(row))


def _current(row):
    """Whether the saved solve still fits the project's inputs, the cuts it used among them."""
    from services.provenance_graph import runs
    from services.workflow_tools import _load_context

    read = runs.read(_load_context(row))
    return runs.results_verdicts(read)["optimisation"].state == "fresh"


def _write_cuts(row, cuts):
    found = co.found_for(_dir(row), cic._inputs(row))
    (_dir(row) / cic.CUTS_FILE).write_text(
        json.dumps({"cuts": cuts, "trials": [], co.FOUND_FOR: found})
    )


def _set_load(row, mw):
    with _edited(row) as n:
        n.loads.at["dc_load", "p_set"] = mw


@pytest.fixture(scope="module")
def _searched_files(tmp_path_factory):
    return tmp_path_factory.mktemp("searched") / "project"


def _hub(user_and_db, network, sidecar):
    db, user = user_and_db
    row = project_registry.create_root(db, user, "Cut Hub")
    d = project_registry.ensure_project_dir(row)
    network.storage_units.at["bess", "p_nom_max"] = (
        1000.0  # the app refuses a size without an upper bound
    )
    network.export_to_netcdf(str(d / "network.nc"))
    (d / "island_config.json").write_text(json.dumps(sidecar))
    (d / "solver_config.json").write_text(
        json.dumps({"island_constraints": True, "mode": "lopf"})
    )
    return row


def _with_proposals(user_and_db):
    """The hub with a campus run that proposes cuts: the campus file is of before the island rows, at a 10 MW battery."""
    row = _hub(user_and_db, _network(), _sidecar())
    ce.draft(row)
    _solve(row)
    ce.run(row, SETTINGS)
    return row


@pytest.fixture
def searched(user_and_db, _searched_files):
    """The hub after a search at its 20 MW load. The search takes long, so it runs once and its files are shared."""
    if not _searched_files.exists():
        row = _with_proposals(user_and_db)
        _search(row)
        shutil.copytree(_dir(row), _searched_files)
        return row
    row = _hub(user_and_db, _network(), _sidecar())
    shutil.copytree(_searched_files, _dir(row), dirs_exist_ok=True)
    return row


@pytest.mark.slow
def test_the_loops_own_design_is_this_site_and_stays_so(searched):
    """No solved size, no size the loop writes to the campus file and no cut makes the cuts old."""
    assert cic.get_cuts(searched)["origin"]["state"] == co.THIS_SITE
    assert _current(searched)
    _solve(searched)
    rec = _of_solve(searched)
    assert (
        rec["state"] == co.THIS_SITE
        and rec["applied"] == len(_file(searched)["cuts"]) > 0
    )
    assert co.sentence(rec) is None
    out = cic.get_cuts(searched)
    assert out["origin"]["state"] == co.THIS_SITE and out["new_search"] is False


@pytest.mark.slow
def test_a_smaller_load_says_the_cuts_are_old_and_a_new_search_gives_a_fresh_start(
    searched,
):
    old, oversized = _file(searched)["cuts"], _battery(searched)
    _set_load(searched, 16.0)
    out = cic.get_cuts(searched)  # edited, not solved yet
    assert (out["origin"]["state"], out["origin"]["changed"], out["new_search"]) == (
        co.EARLIER_SITE,
        ["project"],
        True,
    )
    _solve(searched)
    rec = _of_solve(searched)
    assert (rec["state"], rec["changed"], rec["applied"]) == (
        co.EARLIER_SITE,
        ["project"],
        len(old),
    )
    assert (
        "found for an earlier version of this project. Changed since then: project inputs. "
        in co.sentence(rec)
    )
    assert _file(searched)["cuts"] == old  # nothing is taken back silently
    assert _battery(searched) == pytest.approx(oversized)
    assert cic.get_cuts(searched)["new_search"] is True

    out = _search(searched)
    assert out["trials"][0]["without_cuts"] is True and out["trials"][0]["added"] == []
    assert cic.get_cuts(searched)["origin"]["state"] == co.THIS_SITE
    again, cost = _battery(searched), float(_solved(searched).objective)
    assert again < 0.8 * oversized

    cic.clear_cuts(searched)  # a project that never had the old cuts
    _solve(searched)
    cic._rerun(searched, SETTINGS)
    _search(searched)
    assert (_battery(searched), float(_solved(searched).objective)) == (
        pytest.approx(again),
        pytest.approx(cost),
    )


def _hub_with_binding_cuts(user_and_db):
    """A six-hour hub solved with two headroom cuts that make its battery at least 100 MW larger; with the battery's
    size without them."""
    hours = pd.date_range("2030-07-01", periods=6, freq="h")
    n, sidecar = _network(), _sidecar()
    n.set_snapshots(hours)
    n.optimize(
        solver_name="highs"
    )  # results for some of the hours only are dropped at a load
    sidecar["requirements"]["sustained_h"]["value"] = 3.0
    row = _hub(user_and_db, n, sidecar)
    _solve(row)
    free = _battery(row)
    cuts = [
        {
            "period": 2030,
            "hour": h,
            "scenario": "seamless",
            "kind": "headroom_up",
            "required": 300.0,
        }
        for h in (0, 1)
    ]
    _write_cuts(row, cuts)
    _solve(row)
    assert (
        _battery(row) > free + 100.0 and _of_solve(row)["applied"] == 2
    )  # on their own axis they bind
    return row, cuts, free


def _set_up(row, **solver):
    path = _dir(row) / "solver_config.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), **solver}))


def _hours(row):
    """What the saved solve records of the cuts its hours keep on sizes it did not choose."""
    return co.of_hours(_solved(row))


def _note(row):
    return co.note_of(_solved(row), ON, _dir(row))


@pytest.mark.parametrize("rows", [True, False])
def test_a_run_on_the_sizes_of_the_capacity_run_still_says_what_chose_them(
    user_and_db, rows
):
    row, _, free = _hub_with_binding_cuts(user_and_db)
    _set_load(row, 16.0)
    _solve(row)
    chosen = _of_solve(row)
    assert chosen["state"] == co.EARLIER_SITE and chosen["applied"] == 2
    with _edited(row) as n:
        n.storage_units.loc["bess", "p_nom"] = 200.0
    _set_up(row, fixed_sizes="capacity_run", island_constraints=rows)
    _solve(row)
    assert _battery(row) > free + 100.0
    assert _of_solve(row) == chosen
    hours = _hours(row)
    assert (hours["state"], hours["applied"]) == (co.EARLIER_SITE, 2) if rows else hours is None  # fmt: skip


def test_a_run_on_the_sizes_of_the_capacity_run_says_that_it_left_the_cuts_out(
    user_and_db,
):
    """Four hours instead of six: the reserves are held, the two cuts are not."""
    from services.solver import held_reserves

    row, _, _ = _hub_with_binding_cuts(user_and_db)
    _set_load(row, 16.0)
    _solve(row)
    chosen = _of_solve(row)
    with _edited(row) as n:
        n.set_snapshots(n.snapshots[:4])
    _set_up(row, fixed_sizes="capacity_run")
    _solve(row)
    assert held_reserves.state(_solved(row)) == held_reserves.HELD
    assert _of_solve(row) == chosen
    assert (_hours(row)["applied"], _hours(row)["not_applied"]) == (0, 2)
    note = _note(row)
    assert note.startswith("This design was solved with 2 frequency cuts found for")
    assert (
        "2 frequency cuts were not used in this solve, because the time steps" in note
    )
    assert note.count(co.SEARCH) == 1


@pytest.mark.parametrize("fixed", ["nameplate", "off"])
def test_cuts_held_on_typed_sizes_are_said_of_the_hours_not_of_the_design(
    user_and_db, fixed
):
    """The user chose the 900 MW, by a run on the typed sizes or with nothing left to size."""
    row, _, _ = _hub_with_binding_cuts(user_and_db)
    _set_load(row, 16.0)
    with _edited(row) as n:
        n.storage_units.loc["bess", "p_nom"] = 900.0
        n.storage_units.loc["bess", "p_nom_extendable"] = fixed == "nameplate"
    _set_up(row, fixed_sizes=fixed)
    _solve(row)
    assert _battery(row) == pytest.approx(900.0, abs=1e-3)
    assert _of_solve(row) is None  # no cut chose a size
    assert (_hours(row)["state"], _hours(row)["applied"]) == (co.EARLIER_SITE, 2)
    note = _note(row)
    assert note.startswith(
        "This hourly plan was solved with 2 frequency cuts found for"
    )
    assert co.HOURS_KEEP_MORE in note and "design" not in note


def test_typed_sizes_that_cannot_hold_the_cuts_are_solved_without_and_say_nothing(
    user_and_db,
):
    from services.solver import held_reserves

    row, _, _ = _hub_with_binding_cuts(user_and_db)
    _set_load(row, 16.0)
    with _edited(row) as n:
        n.storage_units.loc["bess", "p_nom"] = 200.0  # two cuts of 300 MW
    _set_up(row, fixed_sizes="nameplate")
    _solve(row)
    solved = _solved(row)
    assert held_reserves.state(solved) == held_reserves.NOT_HELD
    assert solved.meta[co.META_KEY] == {
        "version": co.VERSION,
        "applied": 0,
        "not_applied": 0,
    }
    assert _of_solve(row) is None and _hours(row) is None and _note(row) is None


def test_a_first_plan_that_stays_after_a_second_try_keeps_its_cuts(user_and_db):
    """Load goes unserved with the reserves and without them, so the plan with them stays."""
    from services.solver import held_reserves

    row, _, _ = _hub_with_binding_cuts(user_and_db)
    with _edited(row) as n:
        n.storage_units.loc["bess", "p_nom"] = 900.0
        n.generators.loc["pv", "p_nom"] = 0.1
        n.generators.loc["grid_supply", "p_nom"] = 2.0
    _set_up(row, fixed_sizes="nameplate", voll=10_000.0)
    _solve(row)
    assert held_reserves.state(_solved(row)) == held_reserves.HELD
    assert (_hours(row)["state"], _hours(row)["applied"]) == (co.EARLIER_SITE, 2)
    assert co.HOURS_KEEP_MORE in _note(row)


@pytest.mark.parametrize("axis", ["3 h", "shorter"])
def test_cuts_of_another_time_axis_are_not_used_and_the_result_says_so(
    user_and_db, axis
):
    """A cut names its hour by position: on another axis it would bind another hour, or none."""
    hours = pd.date_range("2030-07-01", periods=6, freq="h")
    row, cuts, free = _hub_with_binding_cuts(user_and_db)
    first = cuts[0]
    cic.remove_cut(row, period=first["period"], hour=first["hour"], kind=first["kind"])
    assert not _current(row)
    _write_cuts(row, cuts)

    with _edited(row) as n:
        n.set_snapshots(
            pd.date_range("2030-07-01", periods=2, freq="3h")
            if axis == "3 h"
            else hours[:4]
        )
    assert "found for other time steps" in cic.get_cuts(row)["origin"]["note"]
    _solve(row)
    rec = _of_solve(row)
    assert (rec["applied"], rec["not_applied"], rec["changed"]) == (0, 2, ["time"])
    assert co.sentence(rec).startswith(
        "2 frequency cuts were not used in this solve, because the time steps changed"
    )
    assert _battery(row) < free + 100.0 and _file(row)["cuts"] == cuts
    assert _current(row)
    cic.clear_cuts(row)
    assert _current(
        row
    )  # the solve did not use them, so it gives the same without them


@pytest.mark.slow
def test_the_engines_rules_are_all_the_frequency_summary_records(searched):
    """A rule added to the summary has to be compared too."""
    assert co._run_rules(_dir(searched)) == co.engine_rules()


# ── the comparison ──────────────────────────────────────────────────────────

FOUND = {
    "project": "p",
    "time": "t",
    "island": "i",
    "campus": "c",
    "rules": {"running_rule": "1"},
}


@pytest.mark.parametrize(
    "now, known, answer",
    [
        ({}, (), (co.THIS_SITE, [])),
        ({"project": "q"}, (), (co.EARLIER_SITE, ["project"])),
        (
            {"project": "q"},
            ("p",),
            (co.THIS_SITE, []),
        ),  # an older recipe's digest of the same inputs
        (
            {"project": "q", "time": "u"},
            (),
            (co.EARLIER_SITE, ["time"]),
        ),  # the inputs hold the axis: only it is named
        ({"time": "u"}, (), (co.EARLIER_SITE, ["time"])),
        ({"island": "j", "campus": "d"}, (), (co.EARLIER_SITE, ["island", "campus"])),
        (
            {"rules": {"running_rule": "1", "event_rule": "1"}},
            (),
            (co.EARLIER_SITE, ["rules"]),
        ),
        (
            {"campus": None},
            (),
            (co.UNKNOWN, []),
        ),  # what cannot be read is never "this site"
        ({"campus": None, "island": "j"}, (), (co.EARLIER_SITE, ["island"])),
    ],
)
def test_what_makes_cuts_old(now, known, answer):
    assert co.compare(FOUND, {**FOUND, **now}, project_known=known) == answer


@pytest.mark.parametrize("found", [None, {}, {**FOUND, "rules": None}])
def test_cuts_without_a_full_record_are_of_unknown_origin(found):
    assert co.compare(found, FOUND) == (co.UNKNOWN, [])


@pytest.mark.parametrize(
    "rec, text",
    [
        (None, None),
        ({"project": "p", "time": "t"}, None),
        ({"applied": 2, "not_applied": 0}, None),
        (
            {"state": co.UNKNOWN, "changed": [], "applied": 0, "not_applied": 1},
            "1 frequency cut was not used in this solve. In that hour the frequency may not hold. "
            + co.SEARCH,
        ),
        (
            {"state": co.EARLIER_SITE, "changed": [], "applied": 1, "not_applied": 0},
            "This design was solved with 1 frequency cut found for an earlier version of this project. Changed since "
            "then: the project. The design may be larger than needed. " + co.SEARCH,
        ),
        ({"state": co.THIS_SITE, "changed": [], "applied": 2, "not_applied": 0}, None),
        (
            {"state": co.THIS_SITE, "changed": [], "applied": 1, "not_applied": 1},
            "1 frequency cut was not used in this solve. In that hour the frequency may not hold. "
            + co.SEARCH,
        ),
        (
            {
                "state": co.EARLIER_SITE,
                "changed": ["time"],
                "applied": 0,
                "not_applied": 2,
            },
            "2 frequency cuts were not used in this solve, because the time steps changed since they were found. In those hours "
            "the frequency may not hold. " + co.SEARCH,
        ),
        (
            {"state": co.UNKNOWN, "changed": [], "applied": 1, "not_applied": 0},
            "This design was solved with 1 frequency cut, and it is not known for which version of this project it was found. "
            "The design may be larger than needed. " + co.SEARCH,
        ),
        (
            {
                "state": co.EARLIER_SITE,
                "changed": ["island", "rules", "project"],
                "applied": 3,
                "not_applied": 0,
            },
            "This design was solved with 3 frequency cuts found for an earlier version of this project. Changed since then: "
            "project inputs, island settings and frequency check rules. The design may be larger than needed. "
            + co.SEARCH,
        ),
    ],
)
def test_the_sentence(rec, text):
    assert co.sentence(rec) == text


@pytest.mark.parametrize(
    "state, changed, applied, text",
    [
        (co.THIS_SITE, [], 3, None),
        (
            co.EARLIER_SITE,
            ["time", "campus"],
            3,
            "The 3 frequency cuts below were found for other time steps, so a solve no longer uses them. In those hours "
            "the frequency may not hold. Search for new cuts below.",
        ),
        (
            co.EARLIER_SITE,
            ["project"],
            3,
            "The 3 frequency cuts below were found for an earlier version of this project. Changed since then: project "
            "inputs. The design may be larger than needed. Search for new cuts below.",
        ),
        (
            co.UNKNOWN,
            [],
            1,
            "It is not known for which version of this project the frequency cut below was found. The design may be "
            "larger than needed. Search for new cuts below.",
        ),
    ],
)
def test_the_page_that_lists_the_cuts_speaks_of_the_cuts(state, changed, applied, text):
    rec = {"state": state, "changed": changed, "applied": applied, "not_applied": 0}
    assert co.in_force_sentence(rec) == text


OLD = {"state": co.EARLIER_SITE, "changed": ["project"], "applied": 2, "not_applied": 0}
LEFT_OUT = {
    "state": co.EARLIER_SITE,
    "changed": ["time"],
    "applied": 0,
    "not_applied": 2,
}
SAME = {"state": co.THIS_SITE, "changed": [], "applied": 2, "not_applied": 0}
CHOSE = (
    "This design was solved with 2 frequency cuts found for an earlier version of this project. Changed since then: "
    "project inputs. The design may be larger than needed. "
)
KEPT = (
    "This hourly plan was solved with 2 frequency cuts found for an earlier version of this project. Changed since "
    "then: project inputs. In some hours it may keep more reserve or inertia than needed, so its running cost may be too high. "
)
NOT_USED = (
    "2 frequency cuts were not used in this solve, because the time steps changed since they were found. In those "
    "hours the frequency may not hold. "
)


@pytest.mark.parametrize(
    "chose, hours, text",
    [
        (None, OLD, KEPT + co.SEARCH),
        (None, SAME, None),
        (None, LEFT_OUT, NOT_USED + co.SEARCH),
        (
            None,
            {**OLD, "state": co.UNKNOWN, "applied": 1},
            "This hourly plan was solved with 1 frequency cut, and it is not known for which version of this project "
            "it was found. In some hours it may keep more reserve or inertia than needed, so its running cost may be too high. "
            + co.SEARCH,
        ),
        (OLD, OLD, CHOSE + KEPT + co.SEARCH),
        (OLD, LEFT_OUT, CHOSE + NOT_USED + co.SEARCH),
        (OLD, SAME, CHOSE + co.SEARCH),
        # what the run that chose the sizes left out says nothing of these hours
        (LEFT_OUT, SAME, None),
        (LEFT_OUT, LEFT_OUT, NOT_USED + co.SEARCH),
        (LEFT_OUT, None, NOT_USED + co.SEARCH),
    ],
)
def test_the_sentence_of_a_solve_on_sizes_it_did_not_choose(chose, hours, text):
    assert co.sentence(chose, hours) == text


def test_only_the_sizes_a_refresh_writes_are_left_out_of_the_campus_file(tmp_path):
    import yaml

    def digest(**units):
        (tmp_path / ce.SUBDIR).mkdir(exist_ok=True)
        (tmp_path / ce.SUBDIR / ce.CAMPUS_FILE).write_text(
            yaml.safe_dump({"campus": {"units": units}})
        )
        return co.campus_digest(tmp_path)

    mine = {"pypsa_name": "bess", "p_mw": {"value": 1.0}, "droop_pct": {"value": 2.0}}
    typed = {"p_mw": {"value": 1.0}}
    base = digest(A=mine, B=typed)
    assert digest(A={**mine, "p_mw": {"value": 9.0}}, B=typed) == base
    assert digest(A={**mine, "droop_pct": {"value": 3.0}}, B=typed) != base
    assert digest(A=mine, B={"p_mw": {"value": 9.0}}) != base


# ── a new search ────────────────────────────────────────────────────────────


@pytest.fixture
def old_cuts(saved):
    """Cuts in force from before the record, and a campus run that proposes one more."""
    (_dir(saved) / cic.CUTS_FILE).write_text(
        json.dumps(
            {
                "cuts": [
                    {
                        "period": 2030,
                        "hour": 0,
                        "scenario": "seamless",
                        "kind": "inertia",
                        "required": 90.0,
                    }
                ],
                "trials": [],
            }
        )
    )
    _propose(saved, [_row(required=25.0)])
    return saved


def _in_force(row):
    data = isl.read_cuts_file(_dir(row))
    return (
        []
        if isl.set_aside(_dir(row), data)
        else [c["required"] for c in data.get("cuts") or []]
    )


def _run(row, solve, rerun):
    return cic.apply_loop(row, solve=solve, rerun=rerun, stop_event=threading.Event())


def test_a_file_without_a_record_reads_unknown_and_keeps_its_bytes(old_cuts):
    before = (_dir(old_cuts) / cic.CUTS_FILE).read_bytes()
    out = cic.get_cuts(old_cuts)
    assert (
        out["origin"]["state"] == co.UNKNOWN
        and out["new_search"] is True
        and out["origin"]["note"]
    )
    assert (_dir(old_cuts) / cic.CUTS_FILE).read_bytes() == before


def test_a_new_search_starts_without_the_old_cuts(old_cuts):
    seen, proposals = [], [[_row(required=25.0)], []]
    out = _run(
        old_cuts,
        lambda p: seen.append(_in_force(p)) or 1.0,
        lambda p: _propose(p, proposals.pop(0)),
    )
    assert seen == [[], [25.0]] and out["stopped"] == "all pass"
    assert [t["trial"] for t in out["trials"]] == [1, 2]
    assert _file(old_cuts)[co.FOUND_FOR]["project"] == cic._inputs(old_cuts)["project"]


def test_a_first_round_that_passes_ends_with_its_own_verdict(old_cuts):
    refreshed = [{"unit": "bess"}]
    out = _run(old_cuts, lambda p: 1.0, lambda p: _propose(p, []) or refreshed)
    assert (out["stopped"], out["applied"], len(out["trials"])) == ("all pass", [], 1)
    assert out["trials"][0]["refreshed"] == refreshed
    assert out["trials"][0]["verdict"] == "pass" and _file(old_cuts)["cuts"] == []


@pytest.mark.parametrize(
    "end",
    [
        RuntimeError("infeasible"),
        RuntimeError("the hub solve ended aborted"),
        KeyboardInterrupt(),
    ],
)
def test_a_first_solve_that_does_not_complete_puts_the_file_back(old_cuts, end):
    before = (_dir(old_cuts) / cic.CUTS_FILE).read_bytes()

    def solve(p):
        assert _in_force(p) == []
        raise end

    with pytest.raises(type(end)):
        _run(old_cuts, solve, None)
    assert (_dir(old_cuts) / cic.CUTS_FILE).read_bytes() == before


def test_after_a_crash_or_in_a_copy_the_old_cuts_are_in_force(
    old_cuts, monkeypatch, tmp_path
):
    def solve(p):
        (tmp_path / cic.CUTS_FILE).write_bytes((_dir(p) / cic.CUTS_FILE).read_bytes())
        assert _in_force(p) == []
        with monkeypatch.context() as m:
            m.setattr(isl, "_PROCESS", "the next process")
            assert _in_force(p) == [90.0]
        raise RuntimeError("stop here")

    with pytest.raises(RuntimeError):
        _run(old_cuts, solve, None)
    data = isl.read_cuts_file(tmp_path)
    assert "set_aside" in data and not isl.set_aside(tmp_path, data)
    assert str(_dir(old_cuts)) not in json.dumps(data)  # the file travels in bundles


@pytest.mark.parametrize("ends", [True, False])
@pytest.mark.parametrize("every", [True, False])
def test_a_cut_taken_back_during_the_first_solve_stays_taken_back(
    old_cuts, ends, every
):
    def solve(p):
        if every:
            cic.clear_cuts(p)
        else:
            cic.remove_cut(p, period=2030, hour=0, kind="inertia")
        if not ends:
            raise RuntimeError("infeasible")
        return 1.0

    with pytest.raises(
        RuntimeError,
        match="were changed while the search ran" if ends else "infeasible",
    ):
        _run(old_cuts, solve, None)
    assert (_file(old_cuts) or {"cuts": []})["cuts"] == []


def test_a_campus_run_that_fails_after_the_first_solve_is_told_with_what_holds_now(
    old_cuts,
):
    def rerun(p):
        raise RuntimeError("no such bus")

    with pytest.raises(
        RuntimeError,
        match="solved without the earlier frequency cuts, and those cuts are gone.*no such bus. Run the campus study",
    ):
        _run(old_cuts, lambda p: 1.0, rerun)
    assert _file(old_cuts)["cuts"] == []


def test_cuts_of_a_changed_site_are_not_added_to_those_in_force(saved):
    _propose(saved, [_row(required=25.0)])

    def rerun(p):
        with _edited(p) as n:
            n.loads["p_set"] = n.loads["p_set"] + 1.0
        _propose(p, [_row(required=40.0)])

    out = _run(saved, lambda p: 1.0, rerun)
    assert out["stopped"] == cic.SITE_CHANGED and [
        c["required"] for c in _file(saved)["cuts"]
    ] == [25.0]


def test_a_first_round_whose_campus_run_needs_a_right_the_user_lost(old_cuts):
    from services import project_write_gate

    def rerun(p):
        raise project_write_gate.RequesterViewOnly()

    out = _run(old_cuts, lambda p: 1.0, rerun)
    assert out["stopped"] == project_write_gate.KIND
    assert out["refused"] == {"trial": 1, "before": "rerun"}
    assert [t["verdict"] for t in out["trials"] or _file(old_cuts)["trials"]] == [
        cic.UNFINISHED
    ]


def test_a_right_lost_during_the_first_solve_stops_before_the_campus_run(old_cuts):
    from services import project_write_gate

    right, campus_runs = {"held": True}, []

    def may_write():
        if not right["held"]:
            raise project_write_gate.RequesterViewOnly()

    out = cic.apply_loop(
        old_cuts,
        solve=lambda p: right.update(held=False) or 1.0,
        rerun=campus_runs.append,
        stop_event=threading.Event(),
        may_write=may_write,
    )
    assert campus_runs == []
    assert out["stopped"] == project_write_gate.KIND
    assert out["refused"] == {"trial": 1, "before": "rerun"}
    # The saved design was made without the old cuts, and the file says so.
    assert _file(old_cuts)["cuts"] == [] and "set_aside" not in _file(old_cuts)


def test_a_refresh_writes_no_origin_for_cuts_that_have_none(old_cuts):
    before = _file(old_cuts)
    cic._restamp_campus(old_cuts, "x")
    assert _file(old_cuts) == before


def _saved_cut(row):
    """One cut in force, found for the project as it is."""
    found = {**co.found_for(_dir(row), cic._inputs(row)), "rules": co.engine_rules()}
    (_dir(row) / cic.CUTS_FILE).write_text(
        json.dumps(
            {
                "cuts": [
                    {
                        "period": 2030,
                        "hour": 0,
                        "scenario": "seamless",
                        "kind": "inertia",
                        "required": 90.0,
                    }
                ],
                "trials": [],
                co.FOUND_FOR: found,
            }
        )
    )
    assert cic.get_cuts(row)["origin"]["state"] == co.THIS_SITE


def test_an_edit_during_the_campus_run_is_not_taken_for_what_the_run_read(
    old_cuts, monkeypatch
):
    """The run read the files at its start, so its cuts are not of the files as they are now."""
    moved = []
    monkeypatch.setattr(ce, "_stale", lambda *a: bool(moved))
    out = _run(
        old_cuts,
        lambda p: 1.0,
        lambda p: (_propose(p, [_row(required=25.0)]), moved.append(1))[0],
    )
    assert out["stopped"] == cic.SITE_CHANGED and _file(old_cuts)["cuts"] == []


def test_cuts_of_an_out_of_date_campus_run_are_not_applied(saved, monkeypatch):
    _ready(saved)
    _propose(saved, [_row(required=125.0)])
    _saved_cut(saved)
    monkeypatch.setattr(ce, "_stale", lambda *a: True)
    monkeypatch.setattr(cic, "_run_job", lambda *a: pytest.fail("the loop started"))
    with pytest.raises(HTTPException) as exc:
        cic.start_apply_job(saved, "u-1")
    assert exc.value.detail["error_kind"] == "campus_cuts_out_of_date"
    assert (
        "the project changed after the last campus run" in exc.value.detail["message"]
    )


@pytest.mark.parametrize("user_edits", [False, True])
def test_a_refresh_does_not_outdate_the_cuts_even_when_it_adds_a_unit(
    ext_hub, user_edits
):
    """At once, not at the end of its trial: the campus run after it can fail."""
    import yaml

    _saved_cut(ext_hub)
    path = ce.campus_dir(ext_hub) / ce.CAMPUS_FILE
    if user_edits:
        spec = yaml.safe_load(path.read_text())
        spec["campus"]["units"]["PV"]["k_sc"] = {"value": 1.3, "source": "user"}
        path.write_text(yaml.safe_dump(spec, sort_keys=False))
    _resolve(ext_hub, pv2=9.0)
    assert any(c.get("added") for c in cic.refresh_ratings(ext_hub))
    origin = cic.get_cuts(ext_hub)["origin"]
    assert (origin["state"], origin["changed"]) == (
        (co.EARLIER_SITE, ["campus"]) if user_edits else (co.THIS_SITE, [])
    )


# ── a solve from before the record ──────────────────────────────────────────

ONE_CUT = {
    "period": 2030,
    "hour": 0,
    "scenario": "seamless",
    "kind": "inertia",
    "required": 9.0,
}


@pytest.mark.parametrize(
    "on, solved, cuts, state",
    [
        (True, True, True, co.UNKNOWN),
        (False, True, True, None),
        (True, False, True, None),
        (True, True, False, None),
    ],
)
def test_a_solve_from_before_the_record(tmp_path, on, solved, cuts, state):
    n = pypsa.Network()
    n.meta = {"assistant_solve_input_fingerprint": "x"} if solved else {}
    if cuts:
        (tmp_path / cic.CUTS_FILE).write_text(json.dumps({"cuts": [ONE_CUT]}))
    rec = co.of_solve(
        n, config=SimpleNamespace(island_constraints=on), project_dir=tmp_path
    )
    assert (rec and rec["state"]) == state


@pytest.mark.parametrize(
    "on, used",
    [
        (False, {"given": 1, "not_applied": 0, "found_for": None}),
        (True, {"given": 0, "not_applied": 0, "found_for": None}),
        (True, None),
    ],
)
def test_a_solve_that_used_no_cuts_never_reads_as_one_from_before_the_record(
    tmp_path, on, used
):
    """The rows were off, or nothing could be sized; switching them on later changes nothing about that solve."""
    (tmp_path / cic.CUTS_FILE).write_text(json.dumps({"cuts": [ONE_CUT]}))
    n = pypsa.Network()
    n.meta = {"assistant_solve_input_fingerprint": "x"}
    setattr(n, isl.CUTS_USED_ATTR, used)
    co.record(
        n,
        SimpleNamespace(island_constraints=on),
        SimpleNamespace(storage_dir=tmp_path),
    )
    assert (
        co.of_solve(
            n, config=SimpleNamespace(island_constraints=True), project_dir=tmp_path
        )
        is None
    )


@pytest.mark.parametrize(
    "broken", ["a list", "a table", "campus keys", "island", "inputs"]
)
def test_files_that_cannot_be_compared_make_the_origin_unknown_and_stop_no_solve(
    tmp_path, monkeypatch, broken
):
    from services.workflow_tools import _record_solve_inputs

    ctx = PyPSAService.build_context()
    ctx.network, ctx.storage_dir = pypsa.Network(), str(tmp_path)
    ctx.solver_state["solver_config"] = ON
    found = {**co.found_for(tmp_path, co.inputs_of(ctx)), "rules": co.engine_rules()}
    if broken == "campus keys":
        (tmp_path / ce.SUBDIR).mkdir()
        (tmp_path / ce.SUBDIR / ce.CAMPUS_FILE).write_text(
            "campus: {units: {}, 5: a, b: c}\n"
        )
        assert co.campus_digest(tmp_path) is None
    elif broken == "island":
        (tmp_path / "island_config.json").write_bytes(b"\xff")
    elif broken == "inputs":
        monkeypatch.setattr(co, "inputs_of", lambda ctx: 1 / 0)
    else:
        found["project"] = ["x"] if broken == "a list" else {"x": 1}
    setattr(
        ctx.network,
        isl.CUTS_USED_ATTR,
        {"given": 1, "not_applied": 0, "found_for": found},
    )
    with PyPSAService.solving_context(ctx):
        _record_solve_inputs(ctx.network, ON)
    meta = ctx.network.meta
    assert meta["assistant_solve_input_fingerprint"]
    assert meta["assistant_solve_exact_input_fingerprint"]
    # a damaged island file is another file than the one the cuts were found for
    said = co.EARLIER_SITE if broken in ("a list", "a table", "island") else co.UNKNOWN
    assert (meta[co.META_KEY]["applied"], meta[co.META_KEY]["state"]) == (1, said)


@pytest.mark.parametrize("folder", ["none", "empty", "unreadable"])
def test_a_solve_without_cuts_has_no_record_where_the_project_has_none(
    tmp_path, folder
):
    if folder == "unreadable":
        (tmp_path / cic.CUTS_FILE).write_text("[")
    where, config = None if folder == "none" else tmp_path, SolverConfig()
    n = pypsa.Network()
    n.meta = {"assistant_solve_input_fingerprint": "x"}
    co.record(n, config, SimpleNamespace(storage_dir=where))
    assert co.META_KEY not in n.meta
    assert co.of_solve(n, config=ON, project_dir=where) is None


def test_a_solve_without_rows_or_a_project_folder_has_no_note(tmp_path):
    assert co.infeasible_line(pypsa.Network(), ON) is None
    ctx = PyPSAService.build_context()
    ctx.network, ctx.storage_dir = pypsa.Network(), None
    ctx.solver_state["solver_config"] = ON
    ctx.network.meta = {
        co.META_KEY: {
            "version": co.VERSION,
            "state": co.UNKNOWN,
            "changed": [],
            "applied": 1,
            "not_applied": 0,
        }
    }
    assert len(co.results_notes(ctx)) == 1  # no folder, so no cuts a study would keep


@pytest.mark.parametrize(
    "meta",
    [
        5,
        [],
        {"state": "earlier_site", "applied": 2, "not_applied": 0},
        {
            "version": co.VERSION,
            "state": "earlier_site",
            "changed": 5,
            "applied": 2,
            "not_applied": 0,
        },
        {
            "version": co.VERSION,
            "state": "<b>",
            "changed": [],
            "applied": 2,
            "not_applied": 0,
        },
        {
            "version": co.VERSION,
            "state": "earlier_site",
            "changed": [],
            "applied": "2",
            "not_applied": 0,
        },
        {
            "version": co.VERSION,
            "state": "earlier_site",
            "changed": [],
            "applied": True,
            "not_applied": 0,
        },
        {
            "version": co.VERSION,
            "state": "earlier_site",
            "changed": [],
            "applied": 10**5000,
            "not_applied": 0,
        },
    ],
)
def test_a_record_this_app_does_not_write_is_not_read(meta):
    """`n.meta` can come with an uploaded file."""
    n = pypsa.Network()
    n.meta = {co.META_KEY: meta, co.HOURS_KEY: meta}
    assert co.of_solve(n) is None and co.of_hours(n) is None


def test_the_job_says_while_its_first_round_runs_without_the_old_cuts(
    old_cuts, monkeypatch
):
    """The page's words for that round (UX): it is none of the trials."""
    _ready(old_cuts)
    seen = []
    monkeypatch.setattr(
        cic,
        "_queue_solve",
        lambda *a: seen.append(cic.apply_status(old_cuts)["without_cuts"]) or 1.0,
    )
    monkeypatch.setattr(cic, "_rerun", lambda *a: [])
    assert cic.start_apply_job(old_cuts, user_id=None)["without_cuts"] is True
    _wait_done(old_cuts)
    assert seen[:2] == [True, False]


@pytest.mark.parametrize("fixed", ["off", "nameplate", "capacity_run"])
@pytest.mark.parametrize("rows", [True, False])
def test_every_solve_takes_away_what_an_earlier_one_kept_in_its_hours(
    tmp_path, fixed, rows
):
    """Beside a new design it would speak of hours that are gone."""
    n = pypsa.Network()
    n.meta = {co.HOURS_KEY: {"version": co.VERSION, **OLD}}
    used = {"given": 1, "not_applied": 0, "found_for": None, "held": False}
    setattr(n, isl.CUTS_USED_ATTR, used if fixed == "off" else None)
    config = SimpleNamespace(island_constraints=rows, fixed_sizes=fixed)
    co.record(n, config, SimpleNamespace(storage_dir=tmp_path))
    assert co.HOURS_KEY not in n.meta
    assert (co.META_KEY in n.meta) == (rows and fixed == "off")


def test_a_re_run_of_fixed_sizes_keeps_the_record_of_the_run_that_chose_them(tmp_path):
    n = pypsa.Network()
    chosen = {
        "version": co.VERSION,
        "state": co.EARLIER_SITE,
        "changed": ["project"],
        "applied": 2,
        "not_applied": 0,
    }
    n.meta = {co.META_KEY: chosen}
    setattr(n, isl.OPERATIONAL_ATTR, True)
    co.record(
        n,
        SimpleNamespace(island_constraints=True),
        SimpleNamespace(storage_dir=tmp_path),
    )
    assert n.meta[co.META_KEY] == chosen
