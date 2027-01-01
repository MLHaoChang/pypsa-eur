"""Recommended GFM settings through the campus driver (E2E demo plan
2026-10-14 §7.2). A run directory written by hand, as the frequency driver's
tests do: the cases are the island-hour E1/E2/E3/E5 rows; E4 is never run;
the result is written beside the frequency check; a run without one refuses."""
import json

import pytest

from gridspine.drivers import campus_study as D
from gridspine.schema.contracts import ContractError
from gridspine.static import frequency as F
from tests.gridspine.test_campus_island_frequency_driver import campus_spec, write_run


def test_the_recommendation_is_written_and_never_runs_e4(tmp_path, monkeypatch):
    run = write_run(tmp_path / "run", campus_spec(scenarios=("seamless", "ups_bridged")))
    D.island_frequency_campus(run)

    def no_e4(*a, **k):
        raise AssertionError("E4 has no GFM: it is never a case")
    monkeypatch.setattr(F, "e4_ups_bridged", no_e4)
    out = D.gfm_settings_campus(run, max_sims=200)
    assert json.loads((run / D.GFM_SETTINGS_JSON).read_text()) == json.loads(json.dumps(out))
    assert "BESS1" in out["settings"]
    # "2030 h0 seamless E3 BESS1": a unit trip names its source, since every source's trip is a case
    assert out["cases"] and all(c["key"].split()[3] in ("E1", "E2", "E3", "E5") for c in out["cases"])
    assert all((c["key"].split()[3] == "E3") == (len(c["key"].split()) == 5) for c in out["cases"])
    assert 0 < out["simulations"] <= 200
    assert out["label"].startswith("heuristic screening")
    assert any(x.startswith("E4") for x in out["excluded"])


def test_it_needs_the_frequency_check(tmp_path):
    run = write_run(tmp_path / "run", campus_spec())
    with pytest.raises(ContractError, match="island_frequency_campus"):
        D.gfm_settings_campus(run)


def test_the_tuning_margin_is_its_own_key_never_gfm_margin(tmp_path):
    from tests.gridspine.test_island_schema import t
    s = campus_spec()
    s["campus"]["island"]["gfm_margin"] = t(0.95)            # I2b's capacity margin
    run = write_run(tmp_path / "a", s)
    D.island_frequency_campus(run)
    assert D.gfm_settings_campus(run, max_sims=60)["margin"] == pytest.approx(0.1)
    s["campus"]["island"]["gfm_tuning_margin"] = t(0.2)
    run = write_run(tmp_path / "b", s)
    D.island_frequency_campus(run)
    assert D.gfm_settings_campus(run, max_sims=60)["margin"] == pytest.approx(0.2)


def test_the_tuning_margin_must_be_below_one(tmp_path):
    from tests.gridspine.test_island_schema import t
    s = campus_spec()
    s["campus"]["island"]["gfm_tuning_margin"] = t(1.0)
    with pytest.raises(ContractError, match=r"gfm_tuning_margin must be in \[0, 1\)"):
        D.load_run_campus(write_run(tmp_path / "run", s))


def test_the_bounds_are_ledgered_as_assumed(tmp_path):
    run = write_run(tmp_path / "run", campus_spec())
    D.island_frequency_campus(run)
    out = D.gfm_settings_campus(run, max_sims=60)
    text = " ".join(out["ledger"])
    for word in ("droop", "H", "tau_f", "i_max", "assumed"):
        assert word in text
    assert any("1–10 %" in x or "1-10 %" in x for x in out["ledger"])


def test_a_stopped_search_writes_nothing(tmp_path):
    """GFM-b review (#303): the driver passes the stop through; a stopped
    search raises and leaves no recommendation behind."""
    from gridspine.static import gfm_tuning as T

    run = write_run(tmp_path / "run", campus_spec(scenarios=("seamless", "ups_bridged")))
    D.island_frequency_campus(run)
    n = [0]

    def stop():
        n[0] += 1
        return n[0] > 2
    with pytest.raises(T.SearchStopped):
        D.gfm_settings_campus(run, max_sims=200, should_stop=stop)
    assert not (run / D.GFM_SETTINGS_JSON).exists()


def test_a_collapse_is_written_as_strict_json(tmp_path, monkeypatch):
    """Guided smoke 2026-10-16 (H2 hub): a collapse's inf RoCoF, nadir and
    capacity delta were written as ``Infinity``, which the route's JSON
    response refused (500). Non-finite floats are written as null, numpy
    scalars as their values."""
    import math

    import numpy as np

    from gridspine.static import gfm_tuning as T

    run = write_run(tmp_path / "run", campus_spec())
    D.island_frequency_campus(run)

    def collapsed(cases, limits, **kw):
        return T.Recommendation(
            achievable=False, changed=True, settings={}, cases=[],
            capacity=[{"case": "c", "kind": "inertia", "delta": math.inf, "feasible": False}],
            comparison=[{"unit": "BESS1", "worst_rocof_hz_per_s": np.float64(math.inf),
                         "worst_nadir_hz": -math.inf, "worst_rocof0_hz_per_s": np.float32(0.5),
                         "ok": np.bool_(False)}],
            simulations=np.int64(3), margin=0.1, bounds=T.GFM_BOUNDS, notes=[math.nan], status="not_achievable")
    monkeypatch.setattr(T, "recommend_gfm_settings", collapsed)
    out = D.gfm_settings_campus(run, max_sims=60)

    def refuse(c):
        raise AssertionError(f"non-strict JSON constant {c}")
    on_disk = json.loads((run / D.GFM_SETTINGS_JSON).read_text(), parse_constant=refuse)
    assert on_disk == out
    assert out["capacity"][0]["delta"] is None and out["notes"] == [None]
    cmp = out["comparison"][0]
    assert cmp["worst_rocof_hz_per_s"] is None and cmp["worst_nadir_hz"] is None
    assert cmp["worst_rocof0_hz_per_s"] == 0.5 and cmp["ok"] is False and out["simulations"] == 3


def test_the_live_h2_collapse_file_is_strict_json_once_ready():
    """The live H2 hub run's pre-fix file (the GUI tests' fixture): every
    non-finite value it holds becomes null under the writer's ``_json_ready``."""
    from pathlib import Path

    path = (Path(__file__).resolve().parents[2] / "pypsa-gui" / "backend" / "tests" / "fixtures"
            / "gfm_settings_h2_collapse_pre_fix.json")
    raw = json.loads(path.read_text())
    text = json.dumps(D._json_ready(raw), allow_nan=False)
    out = json.loads(text, parse_constant=lambda c: pytest.fail(c))
    assert [c["delta"] for c in out["capacity"]] == [None] * len(out["capacity"])
    assert all(c["worst_rocof_hz_per_s"] is None for c in out["comparison"])


def _only_the_genset_start(tmp_path, f_min=None):
    s = campus_spec(scenarios=("ups_bridged",))
    if f_min is not None:
        s["campus"]["island"]["frequency_limits"]["transition"]["f_min_hz"]["value"] = f_min
    run = write_run(tmp_path / "run", s)
    D.island_frequency_campus(run)
    return D.gfm_settings_campus(run)


def test_a_search_without_a_case_is_no_pass_and_names_the_genset_start_that_fails(tmp_path):
    """E8-20: the start sinks to 49.17 Hz at all 3 hours, and the search read "already pass with margin"."""
    out = _only_the_genset_start(tmp_path, f_min=49.9)
    assert out["status"] == "nothing_checked" and out["achievable"] is None and not out["changed"]
    assert out["cases"] == [] and out["simulations"] == 0
    left, ups = out["failing_left_out"]
    assert (left["event"], left["hours"], left["of"], left["first"]) == ("E4", 3, 3, [2030, 0])
    assert "49.17 Hz against 49.9 Hz" in left["why"]
    # 1 MWh in the UPS's batteries, 0.95 MWh of it after its discharge loss, feeds the 20 MW of IT load
    # for 0.95 · 3600 / 20 = 171 s; the project asks for 600 s
    assert ups == {"event": "bridge", "hours": 3, "of": 3, "first": [2030, 0], "why": "UPS1 lasts 171 s, 600 s are needed",
                   "judged": True}


def test_a_search_without_a_case_is_no_pass_where_the_genset_start_holds_either(tmp_path):
    out = _only_the_genset_start(tmp_path)
    assert out["status"] == "nothing_checked" and [x["event"] for x in out["failing_left_out"]] == ["bridge"]


def _bridge(*rows):
    import pandas as pd

    return pd.DataFrame([{"scenario": s, "period": 2030, "hour": h, "unit": "UPS1", "ok": ok, "autonomy_s": a, "needed_s": n,
                          "pickup_complete": done} for s, h, ok, a, n, done in rows],
                        columns=["scenario", "period", "hour", "unit", "ok", "autonomy_s", "needed_s", "pickup_complete"])


def test_the_events_left_out_are_named_beside_a_pass_too():
    """By hand: a planned islanding that cannot be done, one that fails, two starts, an hour without an island."""
    import pandas as pd

    rows = [("E2", 1, True, None), ("E4", 5, False, "nadir"), ("E4", 5, False, "RoCoF"), ("E4", 3, True, None),
            ("E4", 4, None, "not checked"), ("E6", 7, False, float("nan"))]
    stored = pd.DataFrame([{"event": e, "period": 2030, "hour": h, "ok": ok, "binding": b} for e, h, ok, b in rows])
    plan = {(2030, h) for h in range(12)}
    got = {x["event"]: x for x in D._failing_left_out(stored, _bridge(), {"planned_infeasible_hours": [[2030, 2]]},
                                                      [(2030, 9)], plan) if x["judged"]}
    assert got == {
        "island": {"event": "island", "hours": 1, "of": 12, "first": [2030, 9], "why": "the running units cannot form the island",
                   "judged": True},
        "E4": {"event": "E4", "hours": 1, "of": 3, "first": [2030, 5], "why": "nadir", "judged": True},
        "E6": {"event": "E6", "hours": 2, "of": 2, "first": [2030, 2], "why": "it cannot be done", "judged": True}}
    assert D._failing_left_out(stored[:1], _bridge(), {}, [], plan) == []


def test_a_start_that_never_settles_and_a_ups_that_runs_empty_are_named_too():
    """Each block passes its limits, and the pickup still fails its hour (as in ``hour_verdicts``)."""
    import pandas as pd

    stored = pd.DataFrame([{"event": "E4", "period": 2030, "hour": h, "ok": True, "binding": None, "pickup_complete": done}
                           for h, done in ((0, True), (1, False), (1, False), (2, True))])
    ups = _bridge(("ups_bridged", 1, False, 9.0, float("inf"), False), ("ups_bridged", 2, False, 9.0, 15.0, True),
                  ("ups_bridged", 0, True, 60.0, 15.0, True))
    plan = {(2030, 0), (2030, 1), (2030, 2)}
    pickup, bridge = D._failing_left_out(stored, ups, {"bridge_failing_hours": [[2030, 2]]}, [], plan)
    assert pickup == {"event": "E4", "hours": 1, "of": 3, "first": [2030, 1],
                      "why": "it does not settle after the last block it picked up", "judged": True}
    assert bridge == {"event": "bridge", "hours": 1, "of": 3, "first": [2030, 2], "why": "UPS1 lasts 9 s, 15 s are needed",
                      "judged": True}
    # a block that breaks a limit says more than that the pickup ended with it
    stored.loc[2, ["ok", "binding"]] = False, "nadir"
    assert D._failing_left_out(stored, _bridge(), {}, [], plan)[0]["why"] == "nadir"


def test_a_ups_that_runs_empty_is_named_also_where_an_event_of_the_search_fails_in_the_same_hour():
    """At hour 1 a battery runs empty in an E2 that the search has as a case; at hour 2 the UPS is short beside it."""
    import pandas as pd

    stored = pd.DataFrame([{"event": "E2", "period": 2030, "hour": h, "ok": False, "binding": "energy"} for h in (1, 2)])
    ups = _bridge(("ups_bridged", 2, False, 9.0, 15.0, True))
    plan = {(2030, h) for h in range(3)}
    assert D._failing_left_out(stored, ups, {"bridge_failing_hours": [[2030, 1], [2030, 2]]}, [], plan) == [
        {"event": "bridge", "hours": 1, "of": 3, "first": [2030, 2], "why": "UPS1 lasts 9 s, 15 s are needed", "judged": True}]


def test_an_event_that_is_not_judged_is_named_as_that_and_not_as_a_failure():
    import pandas as pd
    from gridspine.static import frequency as F

    rows = [("E4", 0, None, "no result yet"), ("E4", 1, False, "nadir"), ("E4", 1, None, None), ("E6", 0, None, F.TIE_OPEN_NA)]
    stored = pd.DataFrame([{"event": e, "period": 2030, "hour": h, "ok": ok, "binding": b} for e, h, ok, b in rows])
    fails, open_ = D._failing_left_out(stored, _bridge(), {}, [], set())
    assert (fails["first"], fails["judged"]) == ([2030, 1], True)
    assert (open_["event"], open_["hours"], open_["first"], open_["why"], open_["judged"]) == (
        "E4", 1, [2030, 0], "no result yet", False)


@pytest.mark.parametrize("scenarios, f_min", [(("ups_bridged",), 47.5), (("ups_bridged",), 49.9), (("seamless", "ups_bridged"), 49.9)])
def test_every_failing_hour_of_the_check_is_a_case_or_is_left_out_by_name(tmp_path, scenarios, f_min):
    """The hours of ``island_frequency_campus``'s own summary, and the energy of a battery whose event fails is a case."""
    import pandas as pd

    s = campus_spec(scenarios=scenarios)
    s["campus"]["island"]["frequency_limits"]["transition"]["f_min_hz"]["value"] = f_min
    run = write_run(tmp_path / "run", s)
    summary = D.island_frequency_campus(run)
    failing = {tuple(h) for key in ("failing_hours", "bridge_failing_hours") for h in summary[key]}
    stored, bridge = pd.read_csv(run / D.FREQ_EVENTS_CSV), pd.read_csv(run / D.FREQ_BRIDGE_CSV)
    searched = stored[stored["event"].isin(["E1", "E2", "E3", "E5"]) & (stored["ok"].astype(str) == "False")]
    in_search = {(int(p), int(h)) for p, h in zip(searched["period"], searched["hour"])}
    assert failing
    assert len(failing) == 3 and in_search == (failing if "seamless" in scenarios else set())
    for hour in failing - in_search:
        here = [t[(t["period"] == hour[0]) & (t["hour"] == hour[1])] for t in (stored, bridge)]
        one = {k: [h for h in summary[k] if tuple(h) == hour] for k in ("bridge_failing_hours", "planned_infeasible_hours")}
        assert any(x["judged"] for x in D._failing_left_out(*here, one, [], {hour})), hour
    # an hour of the summary that no other row explains is named as well
    (energy,) = D._failing_left_out(stored[:0], bridge[:0], {"bridge_failing_hours": [[2030, 5]]}, [], {(2030, 5)})
    assert (energy["event"], energy["first"]) == ("bridge", [2030, 5])
    fails = pd.DataFrame([{"event": "E1", "period": 2030, "hour": 5, "ok": False, "binding": "battery B runs empty"}])
    gfm = _bridge(("seamless", 5, False, float("nan"), float("nan"), None))
    assert D._failing_left_out(fails, gfm, {"bridge_failing_hours": [[2030, 5]]}, [], {(2030, 5)}) == []
