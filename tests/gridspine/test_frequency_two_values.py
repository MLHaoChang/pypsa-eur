"""
A frequency requirement with two values, one in the project's island settings and one in the campus file
(microgrid walkthrough, issue 05): the checks held to it are not judged, and say so.
"""

import copy
import dataclasses
import json

import pandas as pd
import pytest

from gridspine.drivers import campus_study as D
from gridspine.schema.contracts import ContractError
from gridspine.static import frequency as F
from gridspine.static import governor
from tests.gridspine.test_campus_island_frequency_driver import campus_spec, write_run

ROCOF = "frequency_limits.transition.rocof_hz_per_s"
ROCOF_TEXT = (
    "not judged: the island settings and the campus file hold different values for the rate of change (transition): 2 Hz/s "
    "and 1 Hz/s"
)


def limits(unclear=None, **transition):
    tr = {
        "rocof_hz_per_s": 1.0,
        "f_min_hz": 47.0,
        "f_max_hz": 52.0,
        "qss_band_hz": 1.0,
        **transition,
    }
    st = {"rocof_hz_per_s": 1.0, "f_min_hz": 49.0, "f_max_hz": 51.0, "qss_band_hz": 0.5}
    out = {"transition": tr, "steady_island": st}
    return {**out, F.TWO_VALUES: unclear} if unclear else out


def marked(path, settings, campus):
    return {tuple(path.split(".")[1:]): F.two_values({path: (settings, campus)})[path]}


def metrics(rocof=-0.5, nadir=-0.2, qss=-0.1):
    return F.Metrics(
        rocof, rocof, 500.0, nadir, 0.5, qss, 2.0, {}, None, None, nadir, 0.0
    )


@pytest.mark.parametrize("rocof", [-0.5, -1.5])  # inside both values, and between them
def test_an_event_held_to_a_limit_with_two_values_is_not_judged(rocof):
    v = F.judge(metrics(rocof), limits(marked(ROCOF, 2.0, 1.0)))
    assert v.ok is None and v.binding == ROCOF_TEXT and v.failures == []
    assert not F.failed(v.ok) and not F.passed(v.ok)


def test_it_still_fails_on_another_limit():
    v = F.judge(metrics(-1.5, nadir=-3.5), limits(marked(ROCOF, 2.0, 1.0)))
    assert v.ok is False and v.binding.startswith(
        "transition nadir 46.50 Hz against 47 Hz"
    )
    assert len(v.failures) == 1


@pytest.mark.parametrize(
    "path, broken",
    [
        ("frequency_limits.transition.f_min_hz", dict(nadir=-3.5)),
        ("frequency_limits.steady_island.f_min_hz", dict(nadir=-1.2, qss=-1.1)),
        ("frequency_limits.steady_island.qss_band_hz", dict(nadir=-0.8, qss=-0.7)),
    ],
)
def test_each_limit_can_have_two_values(path, broken):
    m = metrics(**broken)
    assert F.judge(m, limits()).ok is False
    v = F.judge(m, limits(marked(path, 45.0, 47.0)))
    left = (
        [x for x in v.failures if "deviation" in x]
        if "f_min" in path and "steady" in path
        else []
    )
    assert v.ok is (False if left else None) and v.failures == left


def test_a_limit_nothing_is_held_to_marks_nothing():
    assert (
        F.two_values(
            {
                "frequency_limits.steady_island.rocof_hz_per_s": (1, 2),
                "gfm_margin": (0.1, 0.2),
            }
        )
        == {}
    )


def test_a_trip_lies_beyond_both_values():
    path = "frequency_limits.transition.f_min_hz"
    assert F.trip_floor(limits()).lo_hz == 47.0
    assert F.trip_floor(limits(marked(path, 45.0, 47.0))).lo_hz == 45.0
    assert F.trip_floor(limits(marked(path, 48.0, 47.0))).lo_hz == 47.0


def test_the_run_names_the_limit_in_its_rows_and_its_summary(tmp_path):
    run = write_run(tmp_path / "run", campus_spec(), dp_up=(2.0, 2.0, 2.0))
    plain = D.island_frequency_campus(run)
    assert "not_judged" not in plain
    before = pd.read_csv(run / D.FREQ_EVENTS_CSV)
    out = D.island_frequency_campus(run, differences={ROCOF: (2.0, 1.0)})
    events = pd.read_csv(run / D.FREQ_EVENTS_CSV)
    assert out["not_judged"] == [ROCOF_TEXT] and out == json.loads(
        (run / D.FREQ_SUMMARY_JSON).read_text()
    )
    was_ok, now = before["ok"].map(F.passed), events["ok"]
    assert was_ok.any() and not now.map(F.passed).any()
    assert (events["binding"][was_ok] == ROCOF_TEXT).all()
    assert (now.map(F.failed) == ~was_ok).all()  # what broke another limit still fails
    hours = {
        (int(p), int(h)) for p, h in events.loc[was_ok, ["period", "hour"]].to_numpy()
    }
    # every hour of the plan is counted: those left open say why
    left = {(p, h): why for p, h, why in out["not_judged_hours"]}
    failing = {tuple(h) for h in out["failing_hours"]}
    # every hour fails the trip of the battery (E3) on another limit, and an hour that fails is not left open
    assert hours and failing == {(2030, 0), (2030, 1), (2030, 2)} and left == {}
    trips = events[(events["event"] == "E3") & events["i_max_pu"].isna()]
    assert set(trips["unit"]) == {"BESS1"} and trips["ok"].map(F.failed).all()
    assert out["hours_judged"] == out["hours_total"] - len(set(left) - failing)
    with pytest.raises(ContractError, match="settings and the campus file differ"):
        D.gfm_settings_campus(run)


def test_the_governor_note_holds_nothing_to_a_limit_with_two_values(
    tmp_path, monkeypatch
):
    asked = []
    monkeypatch.setattr(
        governor, "frequency_notes", lambda campus, f_min: asked.append(f_min) or []
    )
    run = write_run(tmp_path / "run", campus_spec())
    for path in (None, ROCOF, "frequency_limits.transition.f_min_hz"):
        D.island_frequency_campus(run, differences=path and {path: (48.0, 47.0)})
    assert asked[0] == asked[1] > 40 and asked[2] is None


def test_two_values_of_the_pickup_leave_the_pickup_and_its_bridge_unjudged(tmp_path):
    run = write_run(tmp_path / "run", campus_spec(("ups_bridged",)), genset_online=0.0)
    D.island_frequency_campus(run, differences={"pickup_blocks": ([4.0], [2.0, 2.0])})
    events, bridge = (
        pd.read_csv(run / D.FREQ_EVENTS_CSV),
        pd.read_csv(run / D.FREQ_BRIDGE_CSV),
    )
    assert (
        len(events)
        and events["ok"].isna().all()
        and len(bridge)
        and bridge["ok"].isna().all()
    )
    # whether the pickup completed is that of one of the two values only
    assert (
        events["pickup_complete"].isna().all()
        and bridge["pickup_complete"].isna().all()
    )
    assert set(events["binding"]) == {
        "not judged: the island settings and the campus file hold different values for the pickup blocks: 4 MW and 2 / 2 MW"
    }


def test_a_rocof_window_with_two_values_leaves_the_rocof_unjudged(tmp_path):
    run = write_run(tmp_path / "run", campus_spec(), dp_up=(2.0, 2.0, 2.0))
    out = D.island_frequency_campus(run, differences={"rocof_window_ms": (250, 500)})
    assert out["not_judged"] == [
        "not judged: the island settings and the campus file hold different values for the rate-of-change window: 250 ms and 500 ms"
    ]
    events = pd.read_csv(run / D.FREQ_EVENTS_CSV)
    assert len(events) and not events["ok"].map(F.passed).any()


def test_a_scenario_only_one_file_holds_is_not_judged(tmp_path):
    run = write_run(tmp_path / "run", campus_spec())
    both, one = ["ups_bridged", "seamless"], ["seamless"]
    text = "not judged: the scenario “UPS-bridged” is in {} and not in {}"
    out = D.island_frequency_campus(run, differences={"scenarios": (both, one)})
    assert out["not_judged"] == [text.format("the island settings", "the campus file")]
    out = D.island_frequency_campus(run, differences={"scenarios": (one, both)})
    assert out["not_judged"] == [text.format("the campus file", "the island settings")]
    assert "not_judged" not in D.island_frequency_campus(
        run, differences={"scenarios": (one, one)}
    )


def _relay_run(path, sensitivity):
    """A run whose relays see 1.35 times their pickup in the steady island: enough at 1.2, not at 1.5."""
    from tests.gridspine import test_island_hours as H

    spec = H.campus_spec()
    spec["campus"]["island"]["relay_sensitivity"] = H.t(sensitivity)
    first = H.write_run(path / "first", spec, gen_online=1.0)
    D.island_static_campus(first)
    relay = spec["campus"]["relays"][0]
    for table, current, pickup in (
        ("relays", "relay_ka", "i_pickup_ka"),
        ("earth_relays", "relay_e_ka", "i_pickup_e_ka"),
    ):
        df = pd.read_csv(first / D.ISLAND_STATIC_CSV[table]).set_index("case")
        relay[pickup] = H.t(float(df.at["steady", current]) / 1.35)
    return H.write_run(path / "run", copy.deepcopy(spec), gen_online=1.0)


def _verdicts(run):
    return {
        t: pd.read_csv(run / D.ISLAND_STATIC_CSV[t]).set_index("case").loc["steady"]
        for t in ("relays", "earth_relays")
    }


@pytest.mark.parametrize("settings, campus", [(1.5, 1.2), (1.2, 1.5)])
def test_a_relay_the_two_sensitivities_decide_differently_is_not_judged(
    tmp_path, settings, campus
):
    run = _relay_run(tmp_path, campus)
    assert "not_judged" not in D.island_static_campus(run)
    sees = campus == 1.2
    assert all(("sees" in r["verdict"]) == sees for r in _verdicts(run).values())
    out = D.island_static_campus(
        run, differences={"relay_sensitivity": (settings, campus)}
    )
    text = (
        "not judged: the island settings and the campus file hold different values for the "
        f"relay sensitivity: {settings} and {campus}"
    )
    assert out["not_judged"] == [text]
    assert [2030, 0, "steady", "R1"] in out["not_judged_relay_hours"]
    for r in _verdicts(run).values():
        assert (r["verdict"], r["detail"]) == ("not judged", text)
    # Two values that decide the same leave the verdict.
    D.island_static_campus(
        run, differences={"relay_sensitivity": (campus, campus + 0.01)}
    )
    assert all(("sees" in r["verdict"]) == sees for r in _verdicts(run).values())


@pytest.mark.parametrize(
    "cleared, judged", [(1.19, True), (1.2, False), (1.49, False), (1.5, True)]
)
def test_the_bounds_between_two_sensitivities(cleared, judged):
    """A relay sees the fault from exactly the sensitivity times its pickup."""
    from gridspine.static.island_hours import _two_values

    unclear = F.two_values({"relay_sensitivity": (1.5, 1.2)}, F.RELAY_REQUIREMENT_WORDS)
    row = {"verdict": "blind", "detail": "", "i_pickup_ka": 1.0, "cleared_ka": cleared}
    (out,) = _two_values([row], unclear, "i_pickup_ka", "sees the fault")
    assert (out["verdict"] == "blind") == judged


def test_two_values_of_the_fault_sources_leave_no_relay_passing(tmp_path):
    difference = {"gfl_min_case": ("keep", "drop")}
    run = _relay_run(tmp_path / "sees", 1.2)
    out = D.island_static_campus(run, differences=difference)
    assert {r["verdict"] for r in _verdicts(run).values()} == {"not judged"}
    assert out["not_judged"][0].endswith("minimum fault case: keep and drop")
    run = _relay_run(tmp_path / "blind", 1.5)
    D.island_static_campus(run, differences=difference)
    assert all("blind" in r["verdict"] for r in _verdicts(run).values())


def _open_tie(rows, two, *, blocks=2.0, former=True):
    """The hour of ``test_open_tie_running`` with its tie open, one requirement with two values."""
    from tests.gridspine import test_open_tie_running as OT

    camp = F.campus_frequency_study(
        OT.build_campus(OT.spec_(blocks=blocks, former=former)),
        rows.assign(period=OT.HOUR[0], hour=OT.HOUR[1]),
        [OT.HOUR],
        tie_open=[OT.HOUR],
        unclear=F.two_values(two),
    )
    return camp, OT.base(camp)


def test_off_the_grid_a_load_step_with_two_values_is_not_judged_and_the_unit_trip_is():
    from tests.gridspine.test_open_tie_running import alone

    study, ev = _open_tie(alone(), {"pickup_blocks": ([2.0], [4.0])})
    assert ev.at["E2", "ok"] is None and ev.at["E2", "binding"].startswith(F.NOT_JUDGED)
    reruns = study.events[
        (study.events["event"] == "E2") & study.events["i_max_pu"].notna()
    ]
    assert len(reruns) and reruns["ok"].isna().all()
    assert F.failed(ev.at["E3", "ok"])


def test_no_advice_to_keep_a_genset_running_rests_on_a_check_that_is_not_judged():
    """
    With one value GEN1 kept running passes this hour (``test_open_tie_running``). With two values of
    the load step nothing breaks with it, but that is no pass; "no genset is enough" would be wrong too.
    """
    from tests.gridspine.test_open_tie_running import alone

    study, _ = _open_tie(alone(), {"pickup_blocks": ([2.0], [4.0])})
    (h,) = study.keep_running.to_dict("records")
    assert pd.isna(h["unit"]) and h["note"] == F.KEEP_NOT_JUDGED


def test_no_genset_is_enough_is_still_said_where_another_limit_shows_it():
    from tests.gridspine.test_open_tie_running import rows_

    study, ev = _open_tie(rows_(), {ROCOF: (2.0, 1.0)}, blocks=40.0)
    assert F.failed(ev.at["E2", "ok"])
    (h,) = study.keep_running.to_dict("records")
    assert h["note"] == F.KEEP_NONE


def test_an_island_that_cannot_form_fails_whatever_the_load_step_is():
    from tests.gridspine.test_open_tie_running import rows_

    _, ev = _open_tie(rows_(), {"pickup_blocks": ([2.0], [4.0])}, former=False)
    assert ev["ok"].map(F.failed).all()
    assert ev["binding"].str.startswith(F.NOT_VIABLE).all()


@pytest.mark.parametrize(
    "path, values, left_open",
    [("pickup_blocks", ([2.0], [4.0]), True), (ROCOF, (2.0, 1.0), False)],
)
def test_what_a_ups_did_is_open_only_where_the_step_itself_has_two_values(
    monkeypatch, path, values, left_open
):
    """A limit with two values does not change what the UPS did."""
    from tests.gridspine.test_open_tie_running import alone

    real = F.simulate

    def with_a_ups(*args, **kw):
        trace = real(*args, **kw)
        log = F.UpsLog(drops=[0.1], energy_mwh=0.5, t_online_s=3.0, e_mwh=1.0)
        return dataclasses.replace(trace, ups={"UPS1": log})

    monkeypatch.setattr(F, "simulate", with_a_ups)
    study, _ = _open_tie(alone(), {path: values})
    ok = study.ups.set_index("event")["autonomy_ok"]
    assert (ok["E2"] is None) == left_open and F.passed(ok["E3"])
    assert left_open or F.passed(ok["E2"])
