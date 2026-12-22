"""
E2, E3 and E5 at an hour whose tie is open (owner, 2026-12-22,
OFFGRID-DIESEL-1): only the gensets that run in the hour count. A stopped one
cannot start within the first second. An hour with the tie closed keeps every
built genset, joined.

Oracles: the events run by hand on the running units; the island flow of the
running units; hours built so that an idle diesel is the only former, or the
only help. The campus is ``test_campus_island_frequency_driver``'s: BESS1
(20 MW droop grid former), PV1 (15 MW), GEN1 (10 MW droop, 3 MW minimum load,
5 MW load step), DC_LOAD.
"""

import json
import math

import pandas as pd
import pytest

from gridspine.drivers import campus_study as D
from gridspine.ingest.campus import build_campus
from gridspine.schema.contracts import ContractError
from gridspine.schema.island import ISLAND_UNIT_HOURLY_CSV
from gridspine.static import frequency as F
from gridspine.static import gfm_tuning as T
from gridspine.static import island_hours as IH
from gridspine.static.island_flow import island_flow
from tests.gridspine.test_campus_island_frequency_driver import campus_spec, write_run
from tests.gridspine.test_island_schema import t

HOUR = (2030, 0)
START = ["E2", "E3", "E5"]


def spec_(blocks=2.0, former=True, gen2=False, scenarios=("seamless",)):
    s = campus_spec(scenarios=scenarios)
    s["campus"]["island"]["pickup_blocks"] = t([blocks])
    if not former:
        s["campus"]["units"]["BESS1"]["island"] = {
            "control": "gfl_pq",
            "pf_rated": t(0.95),
        }
    if gen2:
        s["campus"]["units"]["GEN2"] = json.loads(
            json.dumps(s["campus"]["units"]["GEN1"])
        )
    return s


def rows_(load=20.0, pv=10.0, gen=0.0, bess=10.0, gen2=None):
    p = {"DC_LOAD": -load, "BESS1": bess, "PV1": pv, "GEN1": gen, "UPS1": 0.0}
    if gen2 is not None:
        p["GEN2"] = gen2
    return pd.DataFrame({"unit_id": list(p), "p_mw": list(p.values()), "status": 1})


def alone():
    """
    BESS1 alone at 4 MW: its own trip leaves no former, so the hour fails.
    GEN1 at 3 MW beside it covers that trip, and the battery covers GEN1's.
    """
    return rows_(load=12.0, pv=8.0, bess=4.0)


def study(s, rows, tie_open=(HOUR,)):
    camp = build_campus(s)
    hourly = rows.assign(period=HOUR[0], hour=HOUR[1])
    return camp, F.campus_frequency_study(camp, hourly, [HOUR], tie_open=tie_open)


def base(st):
    ev = st.events
    return ev[ev["event"].isin(START) & ev["i_max_pu"].isna()].set_index("event")


# ── the rule ────────────────────────────────────────────────────────────────


def test_an_idle_genset_is_out_of_an_open_tie_hour_and_in_a_closed_one():
    s, rows = spec_(), rows_()
    camp, opened = study(s, rows)
    _, closed = study(s, rows, tie_open=())
    limits, _ = F._limits(camp)
    floor = F.trip_floor(limits, F.equipment(camp))
    every = F.units_from_campus(camp, rows, online=F.built(rows), cold={"GEN1"})
    for st, online in ((opened, F.built(rows) - {"GEN1"}), (closed, F.built(rows))):
        i4 = island_flow(camp, rows, online=online)
        units = F._island_units([u for u in every if u.name in online], i4)
        m = F.metrics(F.e2_load_step(units, 2.0, t_end=20.0, dt=1e-3, floor=floor))
        assert base(st).at["E2", "nadir_hz"] == pytest.approx(m.nadir_hz, abs=1e-12)
        assert base(st).at["E2", "df_qss_hz"] == pytest.approx(m.df_qss_hz, abs=1e-12)
    # two formers share the step on the grid; the battery alone takes it off the grid
    assert base(opened).at["E2", "df_qss_hz"] < base(closed).at["E2", "df_qss_hz"] < 0
    assert opened.losses.at[0, "i4_viable"]


def test_a_running_genset_counts_the_same_whatever_the_tie():
    rows = rows_(gen=5.0, bess=5.0)
    _, opened = study(spec_(), rows)
    _, closed = study(spec_(), rows, tie_open=())
    pd.testing.assert_frame_equal(base(opened), base(closed), check_dtype=False)


def test_the_current_limit_reruns_leave_the_idle_genset_out_too():
    _, opened = study(spec_(), rows_())
    ev = opened.events
    reruns = ev[(ev["event"] == "E2") & ev["i_max_pu"].notna()]
    assert len(reruns) and set(reruns["df_qss_hz"].round(9)) == {
        round(base(opened).at["E2", "df_qss_hz"], 9)
    }


# ── a genset of several units ────────────────────────────────────────────────


def several(unit_mw=2.5, **kw):
    s = spec_(**kw)
    s["campus"]["units"]["GEN1"]["island"]["unit_mw"] = t(unit_mw)
    return s


@pytest.mark.parametrize(
    "p_mw, unit_mw, rating",
    [
        (2.4, 2.5, 2.5),  # just under one unit, and just over it
        (2.5, 2.5, 2.5),
        (2.502, 2.5, 2.5),  # within 0.1 % of a unit
        (2.503, 2.5, 5.0),
        (0.02, 2.5, 2.5),
        (9.0, 2.5, 10.0),
        (10.4, 2.5, 10.0),  # never more than it has
        (9.5, 3.0, 10.0),  # 3 x 3 MW does not carry it: the whole 10 MW
        (5.0, 10.0, 10.0),  # one unit
        (5.0, None, 10.0),
    ],
)
def test_the_fewest_units_that_carry_the_dispatch_run(p_mw, unit_mw, rating):
    camp = build_campus(several(unit_mw) if unit_mw else spec_())
    assert F._running_share(camp, "GEN1", p_mw) * 10.0 == pytest.approx(rating)


def test_an_open_tie_hour_counts_the_running_units_as_a_genset_of_their_size():
    """2 of 4 units of 2.5 MW at 5 MW are one genset of 5 MW, in every event and in the island flow."""
    small = spec_()
    small["campus"]["units"]["GEN1"]["p_mw"] = t(5.0)
    mva = small["campus"]["units"]["GEN1"]["s_mva"]["value"]
    small["campus"]["units"]["GEN1"]["s_mva"] = t(mva / 2.0)
    rows = rows_(gen=4.5, bess=5.5)
    _, four = study(several(), rows)
    _, two = study(small, rows)
    _, whole = study(spec_(), rows)
    cols = ["dp_mw", "rocof0_hz_per_s", "nadir_hz", "df_qss_hz"]
    got, want = (base(x)[cols].astype(float) for x in (four, two))
    pd.testing.assert_frame_equal(got, want, rtol=1e-6)
    assert four.losses.at[0, "dp_ac_mw"] == pytest.approx(
        two.losses.at[0, "dp_ac_mw"], abs=1e-6
    )
    assert (
        base(whole).at["E2", "df_qss_hz"] > got.at["E2", "df_qss_hz"]
    )  # as a whole it was stiffer


def test_a_closed_tie_hour_keeps_every_unit_of_a_genset():
    rows = rows_(gen=4.5, bess=5.5)
    _, one = study(spec_(), rows, tie_open=())
    _, four = study(several(), rows, tie_open=())
    pd.testing.assert_frame_equal(base(one), base(four), check_dtype=False)


def test_one_unit_of_an_idle_genset_is_what_is_kept_running():
    """GEN1's minimum load is 30 %: 3 MW as one machine, 1.5 MW for one of two 5 MW units."""
    _, st = study(several(5.0), rows_(load=10.0, pv=8.0, bess=2.0))
    (h,) = st.keep_running.to_dict("records")
    assert h["unit"] == "GEN1" and h["p_mw"] == pytest.approx(1.5)
    assert h["units"] == 1 and h["note"] == F.KEEP_HELPS


def test_the_first_number_of_units_that_passes_is_named():
    """A 12 MW block is beyond the battery's room and one 2.5 MW unit's load step."""
    s = several(blocks=2.0)
    camp = build_campus(s)
    rows = rows_(gen=0.0)
    got = F._keep_options(camp, rows, {"GEN1"})
    # 1, 2, 3 and 4 units, each at its own minimum load of 30 %
    assert [(more, g, n) for more, _, g, n in got] == [(n, "GEN1", n) for n in (1, 2, 3, 4)]
    assert [mw for _, mw, _, _ in got] == pytest.approx([0.75, 1.5, 2.25, 3.0])


def test_the_idle_units_of_a_running_genset_are_tried_at_its_dispatch_or_their_minimum_load():
    camp = build_campus(several())
    got = F._keep_options(camp, rows_(gen=2.0), set())
    assert [(more, n) for more, _, _, n in got] == [(1, 2), (2, 3), (3, 4)]
    assert [mw for _, mw, _, _ in got] == pytest.approx([2.0, 2.25, 3.0])


def test_the_fewest_units_more_come_first_whichever_genset_they_belong_to():
    s = several(gen2=True)
    s["campus"]["units"]["GEN2"]["island"]["unit_mw"] = t(5.0)
    got = F._keep_options(build_campus(s), rows_(gen=0.0, gen2=0.0), {"GEN1", "GEN2"})
    assert [(more, g) for more, _, g, _ in got][:4] == [(1, "GEN1"), (1, "GEN2"), (2, "GEN1"), (2, "GEN2")]


def test_the_rebuilt_events_of_a_genset_of_several_units_reproduce_the_study():
    rows = rows_(gen=4.5, bess=5.5)
    camp, st = study(several(), rows)
    hourly = rows.assign(period=HOUR[0], hour=HOUR[1])
    ctx = {}
    for event, r in base(st).loc[["E2", "E5"]].iterrows():
        row = r.rename(None).to_dict() | {"event": event}
        args = (camp, hourly, None, row, ctx, (1e-3, 20.0), (5e-3, 10.0))
        units, run, (_, t_end) = F._event_run(*args, tie_open={HOUR})
        m = F.metrics(run(units, t_end))
        assert m.nadir_hz == pytest.approx(r["nadir_hz"], abs=1e-12), event


# ── no hour drops out ───────────────────────────────────────────────────────


def test_an_hour_whose_only_former_is_idle_fails_each_check_with_the_reason():
    camp, st = study(spec_(former=False), rows_())
    b = base(st)
    assert list(b.index) == START
    assert all(F.failed(ok) for ok in b["ok"])
    assert b["binding"].str.startswith(F.NOT_VIABLE).all()
    assert b["binding"].str.contains("no reference").all()
    assert not st.losses.at[0, "i4_viable"]
    # on the grid the genset has joined, so today's rule judges the hour
    _, closed = study(spec_(former=False), rows_(), tie_open=())
    assert not base(closed)["binding"].astype(str).str.startswith(F.NOT_VIABLE).any()


def test_a_not_viable_hour_without_pv_has_no_pv_loss_row():
    _, st = study(spec_(former=False), rows_(pv=0.0, bess=20.0))
    assert list(base(st).index) == ["E2", "E3"]


def test_a_not_viable_hour_asks_for_a_running_former_not_a_cut():
    camp, st = study(spec_(former=False), rows_())
    hourly = rows_().assign(period=HOUR[0], hour=HOUR[1])
    cuts = F.propose_cuts(camp, hourly, st.events, tie_open=[HOUR])
    assert len(cuts) == 1 and not cuts["feasible"].any()
    assert cuts.at[0, "required"] == math.inf
    assert cuts.at[0, "binding"].startswith(F.NOT_VIABLE)
    assert "not a cut" in cuts.at[0, "note"]


# ── every rebuild is the study's own run ────────────────────────────────────


def test_the_rebuilt_open_tie_events_reproduce_the_studys_rows():
    camp, st = study(spec_(), alone())
    assert base(st).loc[["E2", "E5"], "nadir_hz"].notna().all()  # numbers to compare
    hourly = alone().assign(period=HOUR[0], hour=HOUR[1])
    ctx = {}
    for event, r in base(st).iterrows():
        units, run, (_, t_end) = F._event_run(
            camp,
            hourly,
            None,
            r.rename(None).to_dict() | {"event": event},
            ctx,
            (1e-3, 20.0),
            (5e-3, 10.0),
            tie_open={HOUR},
        )
        assert "GEN1" not in {u.name for u in units}
        m = F.metrics(run(units, t_end))
        for col in ("rocof0_hz_per_s", "nadir_hz", "df_qss_hz"):
            assert getattr(m, col) == pytest.approx(r[col], abs=1e-12, nan_ok=True), (
                event
            )


def driver_run(path, s, rows, tie_open=(True, False, False)):
    run = write_run(path, s, genset_online=0.0)
    hourly = pd.concat([rows.assign(period=2030, hour=h) for h in (0, 1, 2)])
    hourly[["unit_id", "period", "hour", "p_mw", "status"]].to_csv(
        run / "campus_hourly.csv", index=False
    )
    pcc = pd.read_csv(run / "campus_pcc.csv").assign(tie_open=list(tie_open))
    pcc.to_csv(run / "campus_pcc.csv", index=False)
    assert (run / ISLAND_UNIT_HOURLY_CSV).is_file()
    return run


def test_the_driver_passes_the_open_hours_to_the_cuts_and_the_gfm_search(
    tmp_path, monkeypatch
):
    run = driver_run(tmp_path / "run", spec_(blocks=12.0), rows_())
    D.island_frequency_campus(run, every_hour=False)
    (run / D.FREQ_E1_HOURLY_CSV).write_text(",".join(F.E1_HOURLY_COLUMNS) + "\n")
    seen = []
    real = F._event_run

    def spy(*a, **k):
        out = real(*a, **k)
        seen.append({u.name for u in out[0]})
        return out

    monkeypatch.setattr(F, "_event_run", spy)
    assert len(D.cuts_campus(run))
    assert seen and all("GEN1" not in names for names in seen)
    seen.clear()

    def no_search(cases, *a, **k):
        assert cases and all("GEN1" not in {u.name for u in c.units} for c in cases)
        raise T.SearchStopped("enough")

    monkeypatch.setattr(T, "recommend_gfm_settings", no_search)
    with pytest.raises(T.SearchStopped):
        D.gfm_settings_campus(run)
    assert seen


def test_the_gfm_search_names_the_hours_no_setting_can_help(tmp_path):
    s = spec_(former=False)
    run = driver_run(tmp_path / "run", s, rows_())
    D.island_frequency_campus(run, every_hour=False)
    out = D.gfm_settings_campus(run, max_sims=5)
    assert any(
        "2030 h0" in x and "cannot form the island" in x for x in out["excluded"]
    )


# ── what would help ─────────────────────────────────────────────────────────


def test_a_genset_kept_running_at_its_minimum_load_helps():
    _, st = study(spec_(), alone())
    assert F.failed(base(st).at["E3", "ok"]) and F.passed(base(st).at["E2", "ok"])
    (h,) = st.keep_running.to_dict("records")
    assert (h["period"], h["hour"], h["unit"]) == (2030, 0, "GEN1")
    assert h["p_mw"] == pytest.approx(3.0)


def test_when_no_single_genset_is_enough_the_study_says_so():
    # 40 MW is beyond the battery and the genset together
    _, st = study(spec_(blocks=40.0), rows_())
    (h,) = st.keep_running.to_dict("records")
    assert pd.isna(h["unit"]) and pd.isna(h["p_mw"])
    assert h["note"] == F.KEEP_NONE


def test_with_every_genset_running_there_is_none_to_keep():
    _, st = study(spec_(blocks=40.0), rows_(gen=5.0, bess=5.0))
    (h,) = st.keep_running.to_dict("records")
    assert pd.isna(h["unit"]) and h["note"] == F.KEEP_NO_IDLE


def test_a_passing_hour_and_a_closed_tie_hour_get_no_advice():
    _, st = study(spec_(), rows_(load=12.0, pv=8.0, gen=3.0, bess=1.0))
    assert not base(st)["ok"].map(F.failed).any() and st.keep_running.empty
    _, closed = study(spec_(blocks=40.0), rows_(), tie_open=())
    assert closed.events["ok"].map(F.failed).any() and closed.keep_running.empty


def test_the_former_kept_running_makes_a_not_viable_hour_pass():
    _, st = study(spec_(former=False, blocks=2.0), rows_(pv=0.0, bess=20.0))
    (h,) = st.keep_running.to_dict("records")
    # GEN1 is then the only former: its own trip leaves none, so it is not enough alone
    assert pd.isna(h["unit"]) and h["note"] == F.KEEP_NONE


def test_the_genset_with_the_least_minimum_load_is_tried_first():
    s = spec_(gen2=True)
    s["campus"]["units"]["GEN2"]["island"]["p_min_pu"] = t(0.1)
    _, st = study(s, rows_(load=12.0, pv=8.0, bess=4.0, gen2=0.0))
    assert st.keep_running.at[0, "unit"] == "GEN2"
    assert st.keep_running.at[0, "p_mw"] == pytest.approx(1.0)


def test_an_unstated_minimum_load_is_said():
    s = spec_()
    del s["campus"]["units"]["GEN1"]["island"]["p_min_pu"]
    _, st = study(s, alone())
    h = st.keep_running.iloc[0]
    assert h["unit"] == "GEN1" and h["p_mw"] == 0.0
    assert "no minimum load is stated" in h["note"]


def test_room_is_made_by_the_running_gensets_first_then_the_battery_then_the_rest():
    camp = build_campus(spec_(gen2=True))

    def p(rows, mw):
        running = {"DC_LOAD", "BESS1", "PV1", "GEN2"}
        out = F._make_room(camp, rows, running, "GEN1", mw, {"GEN1": 1.0, "GEN2": 1.0})
        return None if out is None else dict(zip(out["unit_id"], out["p_mw"]))

    rows = rows_(load=20.0, pv=10.0, bess=5.0, gen2=5.0)
    got = p(rows, 3.0)  # GEN2 down to its own 3 MW, then the battery
    assert (got["GEN1"], got["GEN2"], got["BESS1"]) == pytest.approx((3.0, 3.0, 4.0))
    assert got["PV1"] == 10.0 and got["DC_LOAD"] == -20.0
    assert sum(got.values()) == pytest.approx(0.0)
    # a charging battery is not asked to charge more: the PV gives way
    got = p(rows_(load=8.0, pv=10.0, bess=-2.0, gen2=0.0), 3.0)
    assert (got["BESS1"], got["PV1"]) == pytest.approx((-2.0, 7.0))
    # nothing left to give way
    assert p(rows_(load=2.0, pv=2.0, bess=0.0, gen2=0.0), 3.0) is None


# ── the driver's summaries ──────────────────────────────────────────────────


def test_the_summary_names_the_rule_the_failing_hours_and_the_help(tmp_path):
    run = driver_run(tmp_path / "run", spec_(), alone())
    s = D.island_frequency_campus(run, every_hour=False)
    assert tuple(s) == D.FREQ_SUMMARY_KEYS
    assert s["running_rule"] == F.RUNNING_RULE
    assert [2030, 0] in s["failing_hours"] and s["not_viable_hours"] == []
    assert s["keep_running"] == [[2030, 0, "GEN1", None, 3.0, F.KEEP_HELPS]]
    assert json.loads((run / D.FREQ_SUMMARY_JSON).read_text()) == s
    ledger = " ".join(s["ledger"])
    for words in (
        "tie open",
        "start during the event is not credited",
        "the fewest that can carry",
    ):
        assert words in ledger


def test_a_not_viable_hour_is_a_failing_hour_with_its_reason(tmp_path):
    run = driver_run(tmp_path / "run", spec_(former=False), rows_())
    s = D.island_frequency_campus(run, every_hour=False)
    assert s["failing_hours"] == [[2030, 0]]
    ((period, hour, reason),) = s["not_viable_hours"]
    assert (period, hour) == (2030, 0) and "no reference" in reason


def test_the_static_summary_carries_the_rule_and_keeps_every_built_unit(tmp_path):
    run = driver_run(tmp_path / "run", spec_(), rows_())
    s = D.island_static_campus(run)
    assert tuple(s) == IH.SUMMARY_KEYS and s["running_rule"] == F.RUNNING_RULE
    assert any("steady case" in x and "tie is open" in x for x in s["ledger"])


@pytest.mark.parametrize("stored", ["an earlier rule", None])
def test_a_check_made_under_another_rule_proposes_nothing(tmp_path, stored):
    run = driver_run(tmp_path / "run", spec_(blocks=12.0), rows_())
    D.island_frequency_campus(run)
    path = run / D.FREQ_SUMMARY_JSON
    s = json.loads(path.read_text())
    s.pop("running_rule")
    if stored:
        s["running_rule"] = stored
    path.write_text(json.dumps(s))
    for call in (D.cuts_campus, D.gfm_settings_campus):
        with pytest.raises(ContractError, match="earlier rule"):
            call(run)
    assert not (run / D.FREQ_CUTS_CSV).exists()
