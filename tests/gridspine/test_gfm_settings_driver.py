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
    assert out["cases"] and all(c["key"].split()[-1] in ("E1", "E2", "E3", "E5") for c in out["cases"])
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
    (left,) = out["failing_left_out"]
    assert (left["event"], left["hours"], left["first"]) == ("E4", 3, [2030, 0])
    assert "49.17 Hz against 49.9 Hz" in left["why"]


def test_a_search_without_a_case_is_no_pass_where_the_genset_start_holds_either(tmp_path):
    out = _only_the_genset_start(tmp_path)
    assert out["status"] == "nothing_checked" and out["failing_left_out"] == []


def test_the_events_left_out_are_named_beside_a_pass_too():
    """By hand: a planned islanding that cannot be done, one that fails, two starts, an hour without an island."""
    import pandas as pd

    rows = [("E2", 1, True, None), ("E4", 5, False, "nadir"), ("E4", 5, False, "RoCoF"), ("E4", 3, True, None),
            ("E4", 4, None, "not checked"), ("E6", 7, False, float("nan"))]
    stored = pd.DataFrame([{"event": e, "period": 2030, "hour": h, "ok": ok, "binding": b} for e, h, ok, b in rows])
    got = {x["event"]: x for x in D._failing_left_out(stored, {"planned_infeasible_hours": [[2030, 2]]}, [(2030, 9)])}
    assert got == {
        "island": {"event": "island", "hours": 1, "first": [2030, 9], "why": "the running units cannot form the island"},
        "E4": {"event": "E4", "hours": 1, "first": [2030, 5], "why": "nadir"},
        "E6": {"event": "E6", "hours": 2, "first": [2030, 2], "why": "it cannot be done"}}
    assert D._failing_left_out(stored[:1], {}, []) == []
