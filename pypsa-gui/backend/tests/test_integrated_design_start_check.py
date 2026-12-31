# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The check before a start of the integrated design: everything that is missing at once, in the words of the run itself,
and ready exactly when a start is accepted."""

# ruff: noqa: F811 -- imported shared fixtures.
from __future__ import annotations

import dataclasses
import json
import threading
import time
import uuid

import pytest

from services import solve_queue, year_basis
from services.adequacy.island_config import SIDECAR_NAME
from services.adequacy.occurrence import OutageRateError
from services.integrated_design import contracts as C
from services.integrated_design import (
    engine,
    grid_checks,
    job,
    normal_operation,
    reliability,
    run,
    words,
)
from services.solver_service import SolverConfig
from tests import test_viewer_role_gate as gate
from tests.test_integrated_design_engine import (
    ASSUMED,
    config,
    design,
    hours,
    no_study,  # noqa: F401
    site,
    with_a_hall,
    with_critical,
)
from tests.test_integrated_design_inputs import TEMPLATES
from tests.test_viewer_role_gate import as_user, baseline, world  # noqa: F401


def check(folder, n, *targets, cfg=None):
    goal = C.Goal(C.CAPEX, targets or (hours(150.0),))
    return engine.missing(n, cfg or config(), folder, goal)


def blocking(reasons):
    return [x.why for x in reasons if x.blocks]


# --- everything at once ----------------------------------------------------------------------------------------------


def test_three_things_missing_are_three_reasons(tmp_path):
    n = site()
    n.links["eh_role"] = ""
    n.loads["p_set"] = 0.0
    found = [x for x in check(tmp_path, n, cfg=SolverConfig()) if x.blocks]
    assert [(x.input, x.place) for x in found] == [
        ("Currency year", "finance"),
        ("Grid connection", "connection"),
        ("Electrical load", "loads"),
    ]


def test_a_goal_for_the_critical_load_adds_nothing_that_the_rest_explains(tmp_path):
    n = site()
    n.loads["p_set"] = 0.0
    found = check(tmp_path, n, hours(3.0, C.CRITICAL_LOAD))
    assert [x.input for x in found if x.blocks] == ["Electrical load"]
    n = site()
    n.links["eh_role"] = ""
    found = check(tmp_path, n, hours(3.0, C.CRITICAL_LOAD))
    assert [x.input for x in found if x.blocks] == ["Grid connection"]


def test_every_feeder_that_cannot_be_drawn_is_named(tmp_path):
    n = with_critical(4.0)
    n.links["outage_rate_value"] = n.links["outage_rate_value"].where(n.links.index != "cable")  # fmt: skip
    n.add("Bus", "vital 2", carrier="AC")
    n.buses["eh_critical"] = n.buses.index.str.startswith("vital")
    n.add("Load", "pumps", bus="vital 2", p_set=1.0)
    n.add("Link", "cable 2", bus0="main", bus1="vital 2", p_nom=20.0, eh_role="feeder")
    found = [x for x in check(tmp_path, n) if x.blocks]
    assert [x.input for x in found] == ["Supply of the loads"] * 2
    assert "“cable” has no failure data" in found[0].why
    assert "“cable 2” has no failure data" in found[1].why


def test_every_unit_with_two_sizes_is_named(tmp_path):
    n = site()
    n.generators.loc["spare", "p_nom_mod"] = 5.0
    row = n.generators.loc["spare"]
    n.add("Generator", "spare 2", **{k: row[k] for k in ("bus", "carrier", "p_nom_extendable", "p_nom_max", "p_nom_mod", "capital_cost")})  # fmt: skip
    cfg = config()
    cfg.firm_power_unit_mw = {"spare": 4.0, "spare 2": 3.0}
    one, two = blocking(check(tmp_path, n, cfg=cfg))
    assert "“spare”" in one and "“spare 2”" in two


def test_what_stops_every_solve_is_named_element_by_element(tmp_path):
    n = site()
    n.loads.loc["plant", "bus"] = "gone"
    n.add("Generator", "lost", bus="nowhere", p_nom=1.0, carrier="e")
    found = check(tmp_path, n)
    found = [x for x in found if x.input == "Check before a calculation"]
    assert {x.place for x in found if "“plant”" in x.why or "'plant'" in x.why} == {"loads"}  # fmt: skip
    assert {x.place for x in found if "“lost”" in x.why or "'lost'" in x.why} == {"assets"}  # fmt: skip


def test_a_critical_load_below_nothing_is_named_with_its_place(tmp_path):
    n = with_critical(4.0)
    n.loads.loc["control", "p_set"] = -1.0
    n.loads.loc["plant", "p_set"] = 10.0
    (x,) = [x for x in check(tmp_path, n) if x.blocks]
    assert "less than 0 MW" in x.why and x.place == "loads"
    # Nothing at all for an hour is a load like any other.
    n.loads_t.p_set["control"] = [0.0] + [4.0] * 23
    assert [x for x in check(tmp_path, n) if x.blocks] == []


def test_what_is_known_is_said_although_the_rest_cannot_be_read(tmp_path):
    """A bus is gone: the reading breaks off, and the check before a solve knows why."""
    n = site()
    n.remove("Bus", "far")
    found = [x for x in check(tmp_path, n, cfg=SolverConfig()) if x.blocks]
    assert found[0].input == "Currency year"
    assert any("“far”" in x.why or "'far'" in x.why for x in found)
    assert found[-1].why == engine.NOT_ALL_CHECKED


def test_what_no_version_can_do_is_the_only_reason(tmp_path):
    n = site()
    n.investment_periods = [2030, 2040]
    (only,) = check(tmp_path, n, cfg=SolverConfig())
    assert "stages" in only.why and only.blocks
    export = C.Target("share_delivered", C.EXPORT, ">=", 0.97, C.SHARE, ASSUMED, share_of=C.OF_NO_FAILURES)  # fmt: skip
    (only,) = check(tmp_path, site(), export, cfg=SolverConfig())
    assert "electrical load only" in only.why and only.place == "goal"


# --- the reasons are those of the run --------------------------------------------------------------------------------


def _two_sizes(n, cfg, folder):
    n.generators.loc["spare", "p_nom_mod"] = 5.0
    cfg.firm_power_unit_mw = {"spare": 4.0}


def _no_size(n, cfg, folder):
    own = dict(outage_rate_value=0.05, mttr_hours=24.0, outage_rate_basis="FOR")
    n.add("Generator", "many", bus="main", p_nom=3.0, p_nom_mod=1e-4, carrier="e", **own)  # fmt: skip


def _campus(n, cfg, folder):
    path = grid_checks.own_model(folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{broken")


def _of(table, column, value):
    def broken(n, cfg, folder):
        getattr(n, table)[column] = value

    return broken


def _no_hours(n, cfg, folder):
    n.snapshot_weightings.loc[:] = 0.0


BROKEN = {
    "campus file": (_campus, "Campus file"),
    "price year": (lambda n, cfg, folder: cfg.finance.clear(), "Currency year"),
    "off the grid": (lambda n, cfg, folder: (folder / SIDECAR_NAME).write_text("{broken"), "Settings for running without the grid"),
    "grid connection": (_of("links", "eh_role", ""), "Grid connection"),
    "two sizes": (_two_sizes, "Unit size"),
    "a size too small": (_no_size, "Unit size"),
    "a rate that is none": (_of("links", "outage_rate_value", 1.5), "Failure data"),
    "a rate of an engine": (_of("generators", "outage_rate_value", 1.5), "Failure data"),
    "a repair time below 0": (_of("generators", "mttr_hours", -5.0), "Failure data"),
    "a cost below 0": (_of("generators", "capital_cost", -5.0), "Investment cost"),
    "no hours": (_no_hours, "Hours of the model"),
    "a year that is none": (lambda n, cfg, folder: cfg.finance.update(currency_year="soon"), "Currency year"),
    "a part of a year": (lambda n, cfg, folder: cfg.finance.update(currency_year=2030.5), "Currency year"),
    "no load": (_of("loads", "p_set", 0.0), "Electrical load"),
    "an element of the solve": (_of("generators", "p_min_pu", 2.0), "Check before a calculation"),
}  # fmt: skip


def test_failure_data_that_cannot_be_used_are_named_in_plain_words(tmp_path):
    n = site()
    n.links["outage_rate_value"] = 1.5
    only = "The outage rate of “tie” is 1.5. It must be at least 0 and below 1. Correct it or clear it."  # fmt: skip
    assert blocking(check(tmp_path, n)) == [only]
    n = site(outage_rate_value=1.5)
    n.add("Generator", "a, b (old)", bus="main", carrier="e", p_nom=5.0, outage_rate_value=2.0, outage_rate_basis="FOR", mttr_hours=24.0)  # fmt: skip
    whys = blocking(check(tmp_path, n))
    assert sorted(x[:42] for x in whys) == ["The outage rate of “a, b (old)” is 2. It m", "The outage rate of “spare” is 1.5. It must"]  # fmt: skip
    (why,) = blocking(check(tmp_path, site(outage_rate_basis="EAF")))
    assert why.startswith("The outage rate of “spare” is entered as EAF")

    def say(exc):
        return engine._bad_rates(exc, engine.offers.Offered((), n, {}, ()))

    assert say(ValueError("common-mode data refused on import Link(s): x")) == [
        "An outage rate or a repair time of a grid connection cannot be used. An outage rate must be at least 0 and "
        "below 1. Correct it or clear it."
    ]
    assert say(ValueError("The links differ.")) == ["The links differ."]


@pytest.mark.parametrize("what", BROKEN)
def test_a_run_is_refused_with_the_first_of_the_reasons(tmp_path, what):
    """And so a project that is not ready never gets through, whatever the reason."""
    n, cfg = site(), config()
    BROKEN[what][0](n, cfg, tmp_path)
    found = [x for x in check(tmp_path, n, cfg=cfg) if x.blocks]
    assert BROKEN[what][1] in [x.input for x in found]
    with pytest.raises(job.Refused) as exc:
        design(tmp_path, n, cfg=cfg)
    assert str(exc.value) == found[0].why


@pytest.mark.parametrize(
    "target, why",
    [
        (hours(3.0, C.CRITICAL_LOAD), "marked as critical"),
        (hours(3.0, duration=C.LONG), "Take the goal for one of them out"),
    ],
)
def test_a_goal_the_site_cannot_be_judged_on_is_a_reason(tmp_path, target, why):
    goals = (hours(150.0), target) if target.duration != C.ANY_LENGTH else (target,)
    (said,) = blocking(check(tmp_path, site(), *goals))
    assert why in said
    with pytest.raises(job.Refused) as exc:
        design(tmp_path, site(), *goals)
    assert str(exc.value) == said


def test_a_project_that_a_run_takes_is_ready_and_stays_as_it_is(tmp_path):
    n = site()
    before = n.copy()
    assert check(tmp_path, n) == []
    assert n.generators.equals(before.generators) and n.links.equals(before.links)
    assert list(tmp_path.iterdir()) == []


def test_nothing_is_solved_or_drawn(tmp_path, monkeypatch):
    def never(*_a, **_k):
        raise AssertionError("a calculation")

    monkeypatch.setattr(normal_operation, "dispatch", never)
    monkeypatch.setattr(reliability.Fleet, "look", never)
    monkeypatch.setattr(reliability.Fleet, "confirm", never)
    assert check(tmp_path, site()) == []


# --- what leaves the answer open -------------------------------------------------------------------------------------


def test_a_unit_without_failure_data_does_not_stop_the_run(tmp_path):
    n = site()
    n.add("Generator", "roof", bus="main", p_nom=1.0, carrier="solar")
    (only,) = check(tmp_path, n)
    assert (only.input, only.place, only.blocks) == ("Failure data", "assets", False)
    assert "“roof” has no failure data" in only.why
    base = design(tmp_path, n).result.baseline.result
    kept = {f"{x.text}." for i in base.indices for x in i.held_back}
    assert only.why in kept


def test_a_feeder_that_is_left_out_does_not_stop_the_run(tmp_path):
    (only,) = check(tmp_path, with_a_hall())
    assert (only.input, only.place, only.blocks) == ("Outages of feeders", None, False)


# --- the project as it is saved --------------------------------------------------------------------------------------


@pytest.fixture
def paused():
    q = solve_queue.solve_queue
    q.reset_for_tests()
    q.pause()
    yield q
    q.reset_for_tests()
    q.resume()


def url(name, tail="/check"):
    return f"/api/projects/{name}/integrated-design/run{tail}"


@pytest.mark.parametrize("tid", TEMPLATES)
def test_every_template_has_an_answer_and_the_start_agrees(client, paused, tid):
    r = client.post(f"/api/projects/from_template/{tid}", params={"name": tid})
    assert r.status_code == 200, r.text
    got = client.get(url(tid)).json()
    stops = [x for x in got["reasons"] if x["blocks"]]
    assert got["saved"] is True and got["more"] == 0
    assert got["ready"] is (not stops) is (tid in ("eh_datacenter", "eh_microgrid"))
    r = client.post(url(tid, ""))
    if got["ready"]:
        assert r.status_code == 202, r.text
        # Rooftop solar, wind and solar have no failure data in the templates.
        assert {x["input"] for x in got["reasons"]} == {"Failure data"}
        return
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (422, run.REFUSED)
    assert [r.json()["detail"]["message"]] == [x["why"] for x in stops]
    assert paused.list_jobs() == []


def _ctx(key):
    from services.pypsa_service import PyPSAService

    return PyPSAService.get_context(key)


def test_a_start_names_everything_that_stops_it(client, api_project, paused):
    name = api_project("id-check")
    got = client.get(url(name)).json()
    stops = [x for x in got["reasons"] if x["blocks"]]
    assert [x["where"] for x in stops] == [
        {"id": "finance", "name": words.PLACES["finance"]},
        {"id": "connection", "name": words.PLACES["connection"]},
    ]
    r = client.post(url(name, ""))
    assert r.json()["detail"]["message"] == " ".join(x["why"] for x in stops)
    assert paused.list_jobs() == []


def test_it_says_when_the_open_project_is_not_the_saved_one(
    client, api_project, registry_key_for, monkeypatch
):
    name = api_project("id-open")
    ctx = _ctx(registry_key_for(name))
    ctx.network.loads["p_set"] = 0.0
    ctx.network_revision += 1
    got = client.get(url(name)).json()
    assert got["saved"] is False
    assert "Electrical load" not in [x["input"] for x in got["reasons"]]

    def busy(*_a):
        raise run.StartError(run.BUSY, "The project is being changed. Try again.")

    monkeypatch.setattr(run, "_as_saved", busy)
    assert client.get(url(name)).json()["saved"] is None


def test_the_goal_of_the_project_is_checked_beside_the_rest(
    client, api_project, registry_key_for
):
    name = api_project("id-goal")
    config = _ctx(registry_key_for(name)).solver_state["solver_config"]
    config.design_goal = {"minimise": C.LIFETIME_COST}
    client.post(f"/api/projects/{name}", params={"force": True})
    found = [x["input"] for x in client.get(url(name)).json()["reasons"] if x["blocks"]]
    assert found == ["Goal", "Currency year", "Grid connection"]


def test_a_goal_that_cannot_be_used_is_a_reason_of_its_own(
    client, api_project, paused, monkeypatch
):
    def unusable(*_a, **_k):
        raise run.G.GoalError("no such limit")

    name = api_project("id-unusable")
    monkeypatch.setattr(run.G, "read", unusable)
    first = client.get(url(name)).json()["reasons"][0]
    assert first["input"] == "Goal" and "no such limit" in first["why"]
    assert first["where"]["id"] == "goal"


def test_a_bus_that_is_gone_and_a_year_are_both_named_and_so_does_the_start(
    client, paused, registry_key_for
):
    r = client.post("/api/projects/from_template/eh_microgrid", params={"name": "gone"})
    assert r.status_code == 200, r.text
    ctx = _ctx(registry_key_for("gone"))
    ctx.network.remove("Bus", "mainland")
    ctx.solver_state["solver_config"].finance.pop("currency_year")
    client.post("/api/projects/gone", params={"force": True})
    got = client.get(url("gone")).json()
    stops = [x["why"] for x in got["reasons"] if x["blocks"]]
    assert "Currency year" in [x["input"] for x in got["reasons"]]
    assert any("mainland" in x for x in stops) and engine.NOT_CHECKED not in stops
    r = client.post(url("gone", ""))
    assert r.json()["detail"]["message"] == " ".join(stops)


def test_a_refused_start_names_no_more_than_the_list(
    client, api_project, paused, monkeypatch
):
    many = [engine.Reason("x", f"{i}.", None) for i in range(words.MOST_ROWS + 3)]
    monkeypatch.setattr(run.engine, "missing", lambda *_: many)
    told = client.post(url(api_project("id-long"), "")).json()["detail"]["message"]
    assert told.endswith("49. And 3 more.")
    del many[words.MOST_ROWS :]
    told = client.post(url("id-long", "")).json()["detail"]["message"]
    assert told.endswith("49.")


def test_a_name_of_any_length_costs_no_time_and_is_cut(tmp_path):
    long = "x" * 50_000 + "\n" + "y" * 50_000
    n = site(outage_rate_value=1.5)
    n.links["outage_rate_value"] = 1.5
    n.links = n.links.rename(index={"tie": long})
    began = time.process_time()
    whys = [engine._bad_rates(x, engine.offers.Offered((), n, {}, ())) for x in (
        OutageRateError("outage rate outside [0, 1) on x", bad=[f"{long} (rate 1.5)"]),
        OutageRateError("outage rate outside [0, 1) on x", bad=["a (rate b) (rate 1.5)"]),
    )]  # fmt: skip
    assert time.process_time() - began < 1
    assert len(whys[0][0]) < 250 and "is 1.5." in whys[0][0]
    assert whys[1][0].startswith("The outage rate of “a (rate b)” is 1.5.")
    (first, *_) = blocking(check(tmp_path, n))
    assert "is 1.5." in first and len(first) < 250


def test_the_check_looks_at_no_series_one_by_one(tmp_path, monkeypatch):
    def never(*_a):
        raise AssertionError("looked at")

    monkeypatch.setattr(year_basis, "_inputs", never)
    assert check(tmp_path, site()) == []


def test_a_text_of_the_answer_has_an_end(client, api_project, paused, monkeypatch):
    long = [engine.Reason("n" * 900, "w" * 9000, None)]
    monkeypatch.setattr(run.engine, "missing", lambda *_: long)
    name = api_project("id-text")
    (x,) = client.get(url(name)).json()["reasons"]
    assert (len(x["input"]), len(x["why"])) == (words.MOST_NAME, words.MOST_TEXT)
    told = client.post(url(name, "")).json()["detail"]["message"]
    assert told == x["why"]


def test_a_check_on_top_is_answered_at_once(client, api_project, monkeypatch):
    name = api_project("id-top")
    going, go_on = threading.Event(), threading.Event()

    def slow(*_a):
        going.set()
        assert go_on.wait(60)
        return []

    monkeypatch.setattr(run.engine, "missing", slow)
    got = []
    first = threading.Thread(target=lambda: got.append(client.get(url(name))))
    first.start()
    try:
        assert going.wait(60)
        r = client.get(url(name))
        assert (r.status_code, r.json()["detail"]) == (
            409,
            {"error_kind": run.BUSY, "message": run.CHECK_BUSY},
        )
        # Another project has its turn, and a third one waits.
        with pytest.raises(run.StartError):
            monkeypatch.setattr(run, "MOST_CHECKS", 1)
            run.can_run("other", project_dir=".", project_key="other")
    finally:
        go_on.set()
        first.join()
    assert got[0].status_code == 200 and run._checking == set()
    monkeypatch.setattr(run.engine, "missing", lambda *_: [])
    assert client.get(url(name)).status_code == 200


def test_two_projects_are_checked_at_once_and_no_third(monkeypatch):
    assert run.MOST_CHECKS == 2
    inner = []

    def nested(name, project_dir, project_key):
        inner.append(name)
        for other in ("b", "c")[len(inner) - 1 :][:1]:
            run.can_run(other, project_dir=project_dir, project_key=other)
        return {}

    monkeypatch.setattr(run, "_checked", nested)
    with pytest.raises(run.StartError) as exc:
        run.can_run("a", project_dir=".", project_key="a")
    assert exc.value.kind == run.BUSY and inner == ["a", "b"]
    assert run._checking == set()


def test_an_error_nobody_foresaw_is_no_ready(
    client, api_project, paused, monkeypatch, caplog
):
    secret = "-".join(("a", "secret", "of", "the", "file"))

    def broken(*_a):
        raise RuntimeError(secret)

    name = api_project("id-broken")
    monkeypatch.setattr(run.engine, "missing", broken)
    got = client.get(url(name)).json()
    assert (got["ready"], got["saved"]) == (False, None)
    assert [x["why"] for x in got["reasons"]] == [engine.NOT_CHECKED]
    assert client.post(url(name, "")).status_code == 422
    assert secret not in caplog.text


def test_a_long_list_is_cut_and_says_so(client, api_project, monkeypatch):
    many = [engine.Reason("x", f"{i}.", None) for i in range(words.MOST_ROWS + 3)]
    monkeypatch.setattr(run.engine, "missing", lambda *_: many)
    got = client.get(url(api_project("id-many"))).json()
    assert (len(got["reasons"]), got["more"]) == (words.MOST_ROWS, 3)


def test_the_check_writes_nothing(client, api_project, project_storage_dir):
    name = api_project("id-writes")
    folder = project_storage_dir(name)

    def disk():
        return {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}

    before = disk()
    assert client.get(url(name)).status_code == 200
    assert disk() == before


def test_who_may_see_the_project_may_check_it_and_nobody_else(
    world, as_user, other_org_client
):
    assert as_user(world["viewer"]).get(url(world["project"])).status_code == 200
    member = as_user(gate._member(world["session_local"], gate._org_of(world)))
    for who in (member, other_org_client):
        real, fake = (who.get(url(x)) for x in (world["project"], uuid.uuid4()))
        assert real.status_code == fake.status_code == 404
        assert real.json() == fake.json()


def test_every_place_has_a_name():
    source = json.dumps(dataclasses.asdict(engine.Reason("a", "b", "assets")))
    assert '"place": "assets"' in source
    assert {"assets", "goal", "connection", "loads", "project", "finance"} <= set(words.PLACES)  # fmt: skip
